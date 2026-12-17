"""TypeScript and JavaScript mutants made by replacing single tokens (0050).

There is no TypeScript parser in the standard library, so the rules here are deliberately narrow: a token is changed
only where the scanner's view is enough to know it is code and not a type. What that misses is fewer mutants, never a
wrong one that passes for a real change; whether a mutant still parses is checked in the cell (`check_argv`).
"""

from __future__ import annotations

import posixpath
import re

from adapters.mutation.interface import Mutant
from adapters.mutation.operators import ARITHMETIC, BOOLEAN, COMPARISON, CONSTANT, NOOP_COMMENT, NOOP_STATEMENT, RETURN
from adapters.test_runner.node_test.adapter import NodeTest
from adapters.test_runner.ts_scan import IDENT, NUMBER, PUNCT, REGEX, STRING, TEMPLATE, Token, tokens

NOOP_COMMENT_LINE = "// factory: no-op\n"
NOOP_STATEMENT_LINE = ";\n"
EMPTY_STRING = '""'
UNDEFINED = "undefined"
SOURCE_SUFFIXES = (".ts", ".mts", ".cts", ".js", ".mjs", ".cjs")
NOT_SOURCE_DIRECTORIES = frozenset({"tests", "test", "__tests__", "__mocks__", "node_modules"})
EQUALITY_SWAPS = {"===": "!==", "!==": "===", "==": "!=", "!=": "=="}
ORDER_SWAPS = {"<": "<=", "<=": "<", ">": ">=", ">=": ">"}
SIGN_SWAPS = {"+": "-", "-": "+"}
FACTOR_SWAPS = {"*": "/", "/": "*"}
BOOLEAN_SWAPS = {"&&": "||", "||": "&&"}
LITERAL_SWAPS = {"true": "false", "false": "true"}
# Words after which an operator is not a binary one: no operand stands to its left.
NOT_OPERANDS = frozenset({"return", "typeof", "case", "in", "of", "new", "delete", "void", "throw", "yield", "await",
                          "export", "import", "function", "else", "do", "extends", "instanceof", "default"})
TYPE_DECLARATIONS = ("type", "interface", "declare")
PLAIN_INTEGER = re.compile(r"0|[1-9]\d*")


def _depth(tok: Token) -> tuple[int, int, int]:
    return tok.paren, tok.brace, tok.bracket


def _starts_declaration(toks: list[Token], i: int) -> bool:
    """Whether the statement that starts at this token is an import or a type-only declaration."""
    tok, after = toks[i], toks[i + 1] if i + 1 < len(toks) else None
    if tok.kind != IDENT or after is None:
        return False
    if tok.text == "import":
        return not after.is_("(", ".")  # `import(...)` and `import.meta` are expressions
    if tok.text == "export":
        return after.is_(*TYPE_DECLARATIONS)
    return tok.text in TYPE_DECLARATIONS and after.kind == IDENT


def _type_only(toks: list[Token]) -> set[int]:
    """Indexes of the tokens of imports and of type, interface and declare statements, which hold nothing to mutate.
    Such a statement runs to its `;`, or to the end of the first line on which its brackets are balanced."""
    skipped: set[int] = set()
    i = 0
    while i < len(toks):
        if (i == 0 or toks[i - 1].line < toks[i].line) and _starts_declaration(toks, i):
            depth = _depth(toks[i])
            while i < len(toks):
                skipped.add(i)
                after = toks[i + 1] if i + 1 < len(toks) else None
                if after is None or any(a < b for a, b in zip(_depth(after), depth)):
                    break
                if _depth(after) == depth and (toks[i].is_(";") or after.line > toks[i].line):
                    break
                i += 1
        i += 1
    return skipped


class TypeScriptTokenMutator:
    name = "factory-tokens"
    ecosystem = "typescript"

    def is_source(self, path: str) -> bool:
        return path.endswith(SOURCE_SUFFIXES) and not path.endswith((".d.ts", ".d.mts", ".d.cts")) and \
            not NodeTest().is_test_file(path) and not NOT_SOURCE_DIRECTORIES.intersection(path.split("/")[:-1])

    def mutants(self, path: str, text: str, lines: set[int]) -> list[Mutant]:
        try:
            toks = tokens(text)
        except ValueError:
            return []
        skipped = _type_only(toks)
        found: list[Mutant] = []
        for i, tok in enumerate(toks):
            if tok.line not in lines or i in skipped:
                continue
            for operator, start, end, new in self._changes(text, toks, i):
                column = tok.column + start - tok.start
                found.append(Mutant(path, tok.line, column, operator, text[start:end], new, text[:start] + new + text[end:]))
        return sorted(found, key=lambda m: (m.line, m.column, m.operator))

    @staticmethod
    def _changes(text: str, toks: list[Token], i: int) -> list[tuple[str, int, int, str]]:
        """(operator, start, end, replacement) for the token at `i`."""
        tok = toks[i]
        before = toks[i - 1] if i else None
        after = toks[i + 1] if i + 1 < len(toks) else None
        whole = (tok.start, tok.end)
        # Spaces on both sides tell a comparison from a generic's brackets and a division from most other slashes.
        spaced = text[tok.start - 1:tok.start].isspace() and text[tok.end:tok.end + 1].isspace()
        operand_before = before is not None and (
            before.kind in (NUMBER, STRING, TEMPLATE, REGEX) or before.is_(")", "]")
            or (before.kind == IDENT and before.text not in NOT_OPERANDS))
        if tok.kind == PUNCT:
            if tok.text in EQUALITY_SWAPS:
                return [(COMPARISON, *whole, EQUALITY_SWAPS[tok.text])]
            if tok.text in ORDER_SWAPS and spaced:
                return [(COMPARISON, *whole, ORDER_SWAPS[tok.text])]
            if tok.text in SIGN_SWAPS and operand_before:
                return [(ARITHMETIC, *whole, SIGN_SWAPS[tok.text])]
            if tok.text in FACTOR_SWAPS and operand_before and spaced:
                return [(ARITHMETIC, *whole, FACTOR_SWAPS[tok.text])]
            if tok.text in BOOLEAN_SWAPS:
                return [(BOOLEAN, *whole, BOOLEAN_SWAPS[tok.text])]
            if tok.text == "!" and not operand_before and after is not None and (after.kind == IDENT or after.is_("(")):
                return [(BOOLEAN, *whole, "")]  # `x!`, the non-null assertion, has an operand before it
        elif tok.kind == IDENT and not (before is not None and before.is_(".")):
            if tok.text in LITERAL_SWAPS:
                return [(CONSTANT, *whole, LITERAL_SWAPS[tok.text])]
            if tok.text == "return":
                return TypeScriptTokenMutator._return_change(text, toks, i)
        elif tok.kind == NUMBER and PLAIN_INTEGER.fullmatch(tok.text):
            return [(CONSTANT, *whole, str(int(tok.text) + 1))]
        elif tok.kind == STRING and len(tok.text) > 2:
            module_name = before is not None and (before.is_("from", "import") or (
                before.is_("(") and i >= 2 and toks[i - 2].is_("require", "import")))
            key_or_type = (after is not None and after.is_(":", "|", "&")) or (before is not None and before.is_("|", "&"))
            if not module_name and not key_or_type:
                return [(CONSTANT, *whole, EMPTY_STRING)]
        return []

    @staticmethod
    def _return_change(text: str, toks: list[Token], i: int) -> list[tuple[str, int, int, str]]:
        """The returned expression, up to the `;` of the return statement, replaced by `undefined`. A return with no
        `;` before its block ends is left alone: where its expression ends is the parser's knowledge, not ours."""
        tok = toks[i]
        if i + 1 >= len(toks) or toks[i + 1].is_(";", "}") or toks[i + 1].line != tok.line:
            return []
        for j in range(i + 1, len(toks)):
            if any(a < b for a, b in zip(_depth(toks[j]), _depth(tok))) or (toks[j].is_("}") and _depth(toks[j]) == _depth(tok)):
                return []
            if toks[j].is_(";") and _depth(toks[j]) == _depth(tok):
                start, end = toks[i + 1].start, toks[j - 1].end
                return [] if text[start:end] == UNDEFINED else [(RETURN, start, end, UNDEFINED)]
        return []

    def noops(self, path: str, text: str) -> list[Mutant]:
        base = text if text.endswith("\n") else text + "\n"
        line = base.count("\n") + 1
        return [Mutant(path, line, 0, NOOP_COMMENT, "", NOOP_COMMENT_LINE, base + NOOP_COMMENT_LINE),
                Mutant(path, line, 0, NOOP_STATEMENT, "", NOOP_STATEMENT_LINE, base + NOOP_STATEMENT_LINE)]

    def executable_lines(self, path: str, text: str) -> set[int]:
        try:
            toks = tokens(text)
        except ValueError:
            return set()
        skipped = _type_only(toks)
        return {t.line for i, t in enumerate(toks) if i not in skipped and t.kind in (IDENT, NUMBER, STRING, TEMPLATE)}

    def check_argv(self, path: str) -> list[str]:
        return ["node", "--experimental-strip-types", "--disable-warning=ExperimentalWarning", "--check", path]
