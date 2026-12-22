"""unittest test files read with `ast`, never run: manifest, perturbable sites and the harness command (0046, 0047)."""

from __future__ import annotations

import ast
import bisect
import fnmatch
import hashlib
import posixpath
import random
import re

from adapters.test_runner.codes import (
    DUPLICATE_TEST_ID,
    INTEGER_OFFSETS,
    KIND_INTEGER,
    KIND_STRING,
    KIND_TRUTH,
    MANIFEST_NOT_STATIC,
    MANIFEST_UNPARSEABLE,
    WORDS,
    different_character,
)
from adapters.test_runner.interface import FileManifest, Site
from adapters.interpreters import PYTHON

HARNESS = "/factory/harness/py_unittest.py"
TEST_FILE_PATTERN = "test*.py"  # unittest discovery's default
TEST_PREFIX = "test"
TEST_CASE_SUFFIX = "TestCase"
EQUALITY_METHODS = ("assertEqual", "assertEquals")
TRUTH_SWAP = {"assertTrue": "assertFalse", "assertFalse": "assertTrue"}
SKIP_MARKERS = ("skip", "expectedFailure")
PARSE_ERRORS = (SyntaxError, ValueError, RecursionError)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
NEWLINE = re.compile(r"\r\n|\r|\n")
# One plain single-line literal: no b, f or r prefix, no triple quotes, no implicit concatenation.
PLAIN_STRING = re.compile(r"""[uU]?(?:'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*")""")
# Several of them side by side, which Python joins: how a long expected value is written under a line limit (0172). Only the
# first piece that is not empty is ever changed, so the joined value differs and no line moves.
JOINED_STRINGS = re.compile(rf"(?:{PLAIN_STRING.pattern})(?:\s+(?:{PLAIN_STRING.pattern}))+")
ESCAPE_OR_QUOTE = re.compile(r"""\\.|['"]""", re.S)


class Offsets:
    """Character offsets for `ast` positions. `ast` counts columns in UTF-8 bytes of the line, the spans this module
    hands out index the text, so every position goes through here."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.starts = [0, *(m.end() for m in NEWLINE.finditer(text))]

    def at(self, lineno: int, column: int) -> int:
        start = self.starts[lineno - 1]
        end = self.starts[lineno] if lineno < len(self.starts) else len(self.text)
        return start + len(self.text[start:end].encode("utf-8")[:column].decode("utf-8", "ignore"))

    def span(self, node: ast.AST) -> tuple[int, int]:
        return self.at(node.lineno, node.col_offset), self.at(node.end_lineno, node.end_col_offset)  # type: ignore[attr-defined]

    def line_column(self, offset: int) -> tuple[int, int]:
        line = bisect.bisect_right(self.starts, offset)
        return line, offset - self.starts[line - 1]


def dotted(node: ast.AST) -> str:
    """`a.b.c` for a name or attribute chain, "" for anything else (a call, a subscript)."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and (head := dotted(node.value)):
        return f"{head}.{node.attr}"
    return ""


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _test_methods(cls: ast.ClassDef) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    """The class's own test methods; of two with one name the later wins, as it does when the class body runs."""
    return {n.name: n for n in cls.body if isinstance(n, FUNCTIONS) and n.name.startswith(TEST_PREFIX)}


def _marked_skip(node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any(marker in ast.unparse(d) for d in node.decorator_list for marker in SKIP_MARKERS)


class _Module:
    def __init__(self, text: str) -> None:
        self.tree = ast.parse(text)
        self.offsets = Offsets(text)
        self.top = [n for n in self.tree.body if isinstance(n, ast.ClassDef)]
        self.classes = {c.name: c for c in self.top}
        self.imported = {(a.asname or a.name).split(".")[0] for n in ast.walk(self.tree)
                         if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}

    def resolve(self, cls: ast.ClassDef, trail: tuple[str, ...] = ()) -> tuple[bool, dict, list[str]]:
        """(is a test class, test methods own first then inherited in base order, bases that live in another module).

        A base named ...TestCase makes a test class without being read: unittest's own bases declare no tests. Any
        other imported base may bring tests this file does not show, so it is reported."""
        is_test, methods, foreign = False, dict(_test_methods(cls)), []
        for base in cls.bases:
            name = dotted(base)
            local = self.classes.get(name)
            if local is not None and local is not cls and name not in trail:
                inherited_test, inherited, inherited_foreign = self.resolve(local, (*trail, cls.name))
                is_test = is_test or inherited_test
                foreign += inherited_foreign
                for method_name, method in inherited.items():
                    methods.setdefault(method_name, method)
            elif name.endswith(TEST_CASE_SUFFIX):
                is_test = True
            elif not name or name.split(".")[0] in self.imported:
                foreign.append(name or ast.unparse(base))
        return is_test, methods, foreign


def _literal(value: str, quote: str) -> str:
    """`value` as a Python literal in the quote character the test's author used."""
    body = repr(value)
    had, body = body[0], body[1:-1]
    if had != quote:
        def requote(m: re.Match[str]) -> str:
            return had if m[0] == "\\" + had else "\\" + quote if m[0] == quote else m[0]
        body = ESCAPE_OR_QUOTE.sub(requote, body)
    literal = f"{quote}{body}{quote}"
    return literal if ast.literal_eval(literal) == value else repr(value)


class PythonUnittest:
    name = "unittest"
    ecosystem = "python"

    def is_test_file(self, path: str) -> bool:
        return path.endswith(".py") and fnmatch.fnmatchcase(posixpath.basename(path), TEST_FILE_PATTERN)

    def manifest(self, path: str, text: str) -> FileManifest:
        try:
            module = _Module(text)
        except PARSE_ERRORS as exc:
            return FileManifest(path, (), {}, _sha(text), ((MANIFEST_UNPARSEABLE, f"{path}: {exc}"),))
        ids: list[str] = []
        bodies: dict[str, str] = {}
        problems: list[tuple[str, str]] = []
        spans: set[tuple[int, int]] = set()
        if any(isinstance(n, ast.AST) and getattr(n, "name", "") == "load_tests" for n in module.tree.body) or \
                "load_tests" in module.imported:
            problems.append((MANIFEST_NOT_STATIC, f"{path}: load_tests decides which tests run"))
        for cls in module.top:
            if module.classes[cls.name] is not cls:  # a later class of the same name replaces this one at import
                problems.append((DUPLICATE_TEST_ID, cls.name))
                continue
            is_test, methods, foreign = module.resolve(cls)
            if foreign and (is_test or methods):
                problems.append((MANIFEST_NOT_STATIC,
                                 f"{path}: class {cls.name} inherits from {', '.join(foreign)}, defined in another module"))
            if not is_test:
                continue
            own = [n.name for n in cls.body if isinstance(n, FUNCTIONS) and n.name.startswith(TEST_PREFIX)]
            problems += [(DUPLICATE_TEST_ID, f"{cls.name}.{n}") for n in sorted(set(own)) if own.count(n) > 1]
            for method_name, method in methods.items():
                test_id = f"{cls.name}.{method_name}"
                start, end = module.offsets.span(method)
                ids.append(test_id)
                bodies[test_id] = _sha(text[start:end])
                spans.add((start, end))
        shared, at = [], 0
        for start, end in sorted(spans):
            shared.append(text[at:start])
            at = end
        shared.append(text[at:])
        return FileManifest(path, tuple(ids), bodies, _sha("".join(shared)), tuple(problems))

    def sites(self, path: str, text: str) -> list[Site]:
        try:
            module = _Module(text)
        except PARSE_ERRORS:
            return []
        found: list[Site] = []
        for cls in module.top:
            if module.classes[cls.name] is not cls or _marked_skip(cls) or not module.resolve(cls)[0]:
                continue
            for method_name, method in _test_methods(cls).items():
                if _marked_skip(method):
                    continue
                for start, end, kind in self._method_sites(module.offsets, method):
                    line = module.offsets.line_column(start)[0]
                    found.append(Site(path, f"{cls.name}.{method_name}", line, start, end, kind))
        return found

    @staticmethod
    def _method_sites(offsets: Offsets, method: ast.FunctionDef | ast.AsyncFunctionDef) -> list[tuple[int, int, str]]:
        """Only top-level statements, and none below a statement that can end the test early (a return, a raise, a
        skipTest): the changed assertion is then reached whenever the body runs to it (0047 point 2)."""
        text, spans = offsets.text, []
        for statement in method.body:
            if isinstance(statement, (ast.Return, ast.Raise)):
                break
            call = statement.value if isinstance(statement, ast.Expr) else None
            if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                    and isinstance(call.func.value, ast.Name) and call.func.value.id == "self"):
                continue
            method_name = call.func.attr
            if method_name == "skipTest":
                break
            if any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg != "msg" for k in call.keywords):
                continue
            if method_name in EQUALITY_METHODS and len(call.args) == 2:
                literals = [(a, kind) for a in call.args if (kind := _literal_kind(offsets, a))]
                if len(literals) == 1:
                    spans.append((*_changeable(offsets, literals[0][0]), literals[0][1]))
            elif method_name in TRUTH_SWAP and call.args:
                receiver_end = offsets.span(call.func.value)[1]
                if m := re.compile(r"\s*\.\s*" + method_name).match(text, receiver_end):
                    spans.append((m.end() - len(method_name), m.end(), KIND_TRUTH))
        return spans

    def perturb(self, text: str, site: Site, rng: random.Random) -> str:
        old = text[site.start:site.end]
        if site.kind == KIND_STRING and PLAIN_STRING.fullmatch(old):
            value = ast.literal_eval(old)
            at = rng.randrange(len(value))
            new = _literal(value[:at] + different_character(value[at], rng) + value[at + 1:], old[-1])
        elif site.kind == KIND_INTEGER:
            new = str(ast.literal_eval(old) + rng.choice(INTEGER_OFFSETS))
        elif site.kind == KIND_TRUTH and old in TRUTH_SWAP:
            new = TRUTH_SWAP[old]
        else:
            raise ValueError(f"no {site.kind} site at {site.path}:{site.line}")
        perturbed = text[:site.start] + new + text[site.end:]
        ast.parse(perturbed)
        return perturbed

    def synthetic(self, must_pass: bool, rng: random.Random) -> tuple[str, str, str]:
        first, second = rng.sample(WORDS, 2)
        method = f"test_{rng.choice(WORDS)}"
        cls = f"{first.capitalize()}{second.capitalize()}Test"
        actual = rng.randrange(2, 1000)
        expected = actual if must_pass else actual + rng.choice(INTEGER_OFFSETS)
        text = (f"import unittest\n\n\nclass {cls}(unittest.TestCase):\n    def {method}(self):\n"
                f"        self.assertEqual({actual}, {expected})\n\n\n"
                'if __name__ == "__main__":\n    unittest.main()\n')
        return f"test_{first}_{second}.py", text, f"{cls}.{method}"

    def argv(self, path: str) -> list[str]:
        return [PYTHON, HARNESS, path]

    def env(self) -> dict[str, str]:
        return {"PYTHONPATH": "/env/python", "PYTHONDONTWRITEBYTECODE": "1"}


def _changeable(offsets: Offsets, node: ast.expr) -> tuple[int, int]:
    """Where `perturb` changes a literal: all of it, or the first piece with a character in it when several are joined."""
    start, end = offsets.span(node)
    text = offsets.text[start:end]
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and not PLAIN_STRING.fullmatch(text):
        piece = next(m for m in PLAIN_STRING.finditer(text) if ast.literal_eval(m[0]))
        return start + piece.start(), start + piece.end()
    return start, end


def _literal_kind(offsets: Offsets, node: ast.expr) -> str:
    """The site kind of an argument, "" when it is not a literal `perturb` can change."""
    if not isinstance(node, ast.Constant):
        return ""
    if isinstance(node.value, str) and node.value:
        start, end = offsets.span(node)
        text = offsets.text[start:end]
        return KIND_STRING if PLAIN_STRING.fullmatch(text) or JOINED_STRINGS.fullmatch(text) else ""
    return KIND_INTEGER if isinstance(node.value, int) and not isinstance(node.value, bool) else ""
