"""Python mutants made by splicing the original text at `ast` node positions, so a mutant differs from the candidate
in one place and nowhere else (0050)."""

from __future__ import annotations

import ast
import posixpath
import re

from adapters.mutation.interface import Mutant
from adapters.mutation.operators import ARITHMETIC, BOOLEAN, COMPARISON, CONSTANT, NOOP_COMMENT, NOOP_STATEMENT, RETURN
from adapters.test_runner.python_unittest.adapter import PARSE_ERRORS, Offsets, PythonUnittest, dotted

NOOP_COMMENT_LINE = "# factory: no-op\n"
NOOP_STATEMENT_LINE = "pass\n"
EMPTY_STRING = '""'
TEST_DIRECTORIES = frozenset({"tests", "test"})
LOG_RECEIVERS = frozenset({"logging", "logger", "log"})
COMPARISONS: dict[type, tuple[str, str]] = {ast.Eq: ("==", "!="), ast.NotEq: ("!=", "=="), ast.Lt: ("<", "<="),
                                            ast.LtE: ("<=", "<"), ast.Gt: (">", ">="), ast.GtE: (">=", ">")}
ARITHMETICS: dict[type, tuple[str, str]] = {ast.Add: ("+", "-"), ast.Sub: ("-", "+"), ast.Mult: ("*", "/"),
                                            ast.Div: ("/", "*")}
BOOLEANS: dict[type, tuple[str, str]] = {ast.And: ("and", "or"), ast.Or: ("or", "and")}
SCOPES = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


def _is_none(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _is_text(node: ast.AST) -> bool:
    return isinstance(node, ast.JoinedStr) or (isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)))


def _docstrings(tree: ast.AST) -> list[ast.Expr]:
    return [n.body[0] for n in ast.walk(tree) if isinstance(n, SCOPES) and n.body and isinstance(n.body[0], ast.Expr)
            and isinstance(n.body[0].value, ast.Constant) and isinstance(n.body[0].value.value, str)]


def _left_alone(tree: ast.AST) -> set[int]:
    """ids of the nodes no operator touches: a change there is mostly an equivalent mutant or noise (0050 point 2)."""
    roots: list[ast.AST] = list(_docstrings(tree))
    for node in ast.walk(tree):
        if isinstance(node, (ast.arg, ast.AnnAssign)) and node.annotation is not None:
            roots.append(node.annotation)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.returns is not None:
            roots.append(node.returns)
        elif isinstance(node, ast.JoinedStr):
            roots.append(node)
        elif isinstance(node, ast.Call):
            name = dotted(node.func)
            loop_bound = name == "range" and any(isinstance(n, ast.Call) and dotted(n.func) == "len"
                                                 for a in node.args for n in ast.walk(a))
            if name == "print" or loop_bound or LOG_RECEIVERS.intersection(name.split(".")[:-1]):
                roots.append(node)
        elif isinstance(node, (ast.Assign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets):
                roots.append(node.value)
    return {id(n) for root in roots for n in ast.walk(root)}


class PythonAstMutator:
    name = "factory-ast"
    ecosystem = "python"

    def is_source(self, path: str) -> bool:
        directories, base = path.split("/")[:-1], posixpath.basename(path)
        return path.endswith(".py") and not PythonUnittest().is_test_file(path) and base != "conftest.py" and \
            not TEST_DIRECTORIES.intersection(directories)

    def mutants(self, path: str, text: str, lines: set[int]) -> list[Mutant]:
        try:
            tree = ast.parse(text)
        except PARSE_ERRORS:
            return []
        offsets = Offsets(text)
        skip = _left_alone(tree)
        edits: set[tuple[int, int, str, str]] = set()  # (start, end, operator, replacement)

        def swap_between(left: ast.AST, right: ast.AST, swap: tuple[str, str], operator: str) -> None:
            # The operator token has no node of its own: it is what stands between the operands, give or take
            # brackets. Anything else there (a comment) and the mutant is not made.
            start, end = offsets.span(left)[1], offsets.span(right)[0]
            if m := re.fullmatch(rf"([\s)\\]*){re.escape(swap[0])}[\s(\\]*", text[start:end]):
                at = start + len(m[1])
                edits.add((at, at + len(swap[0]), operator, swap[1]))

        for node in ast.walk(tree):
            if id(node) in skip:
                continue
            if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in COMPARISONS:
                if not _is_none(node.left) and not _is_none(node.comparators[0]):
                    swap_between(node.left, node.comparators[0], COMPARISONS[type(node.ops[0])], COMPARISON)
            elif isinstance(node, ast.BinOp) and type(node.op) in ARITHMETICS:
                if not _is_text(node.left) and not _is_text(node.right):
                    swap_between(node.left, node.right, ARITHMETICS[type(node.op)], ARITHMETIC)
            elif isinstance(node, ast.BoolOp):
                swap_between(node.values[0], node.values[1], BOOLEANS[type(node.op)], BOOLEAN)
            elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
                start = offsets.span(node)[0]
                if m := re.compile(r"not\s*").match(text, start):  # the keyword only: the operand keeps its brackets
                    edits.add((start, m.end(), BOOLEAN, ""))
            elif isinstance(node, ast.Constant):
                value = node.value
                new = str(not value) if isinstance(value, bool) else str(value + 1) if isinstance(value, int) else \
                    EMPTY_STRING if isinstance(value, str) and value else ""
                if new:
                    edits.add((*offsets.span(node), CONSTANT, new))
            elif isinstance(node, ast.Return) and node.value is not None and not _is_none(node.value):
                edits.add((*offsets.span(node.value), RETURN, "None"))

        found: list[Mutant] = []
        for start, end, operator, new in edits:
            line, column = offsets.line_column(start)
            mutated = text[:start] + new + text[end:]
            if line not in lines or mutated == text:
                continue
            try:
                ast.parse(mutated)
            except PARSE_ERRORS:
                continue
            found.append(Mutant(path, line, column, operator, text[start:end], new, mutated))
        return sorted(found, key=lambda m: (m.line, m.column, m.operator, m.mutated))

    def noops(self, path: str, text: str) -> list[Mutant]:
        base = text if text.endswith("\n") else text + "\n"
        line = base.count("\n") + 1
        return [Mutant(path, line, 0, NOOP_COMMENT, "", NOOP_COMMENT_LINE, base + NOOP_COMMENT_LINE),
                Mutant(path, line, 0, NOOP_STATEMENT, "", NOOP_STATEMENT_LINE, base + NOOP_STATEMENT_LINE)]

    def executable_lines(self, path: str, text: str) -> set[int]:
        try:
            tree = ast.parse(text)
        except PARSE_ERRORS:
            return set()
        docstrings = {id(d) for d in _docstrings(tree)}
        return {n.lineno for n in ast.walk(tree) if isinstance(n, ast.stmt) and id(n) not in docstrings}

    def check_argv(self, path: str) -> list[str]:
        """Empty: no check is needed in the cell, `mutants` only returns texts that `ast.parse` accepted. The contract
        allows None for this; an empty list says the same without a None for the caller to trip on."""
        return []
