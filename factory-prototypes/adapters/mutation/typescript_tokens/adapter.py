"""TypeScript and JavaScript mutants made by replacing single tokens (0050).

There is no TypeScript parser in the standard library, so the rules here are deliberately narrow: a token is changed
only where the scanner's view is enough to know it is code and not a type. What that misses is fewer mutants, never a
wrong one that passes for a real change; whether a mutant still parses is checked in the cell (`check_argv`).
"""

from __future__ import annotations

import re

from adapters.interpreters import NODE

CHECK_HARNESS = "/factory/harness/ts_check.mjs"
from adapters.mutation.interface import Mutant
from adapters.mutation.operators import (ARITHMETIC, BOOLEAN, CALL_TO_NONE, COMPARISON, CONSTANT, DELETE_STATEMENT,
                                         NOOP_COMMENT, NOOP_STATEMENT, RETURN, RETURN_DEFAULT)
from adapters.test_runner.node_test.adapter import NodeTest
from adapters.test_runner.ts_scan import IDENT, NUMBER, PUNCT, REGEX, STRING, TEMPLATE, Token, matching, tokens

NOOP_COMMENT_LINE = "// factory: no-op\n"
NOOP_STATEMENT_LINE = ";\n"
EMPTY_STRING = '""'
UNDEFINED = "undefined"
EMPTY_STATEMENT = ";"
RETURN_UNDEFINED = "return undefined; "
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
# Tokens after which a token that starts a line starts a statement (0055's statement operators work on these only).
STATEMENT_ENDS = (";", "{", "}")
# First words of statements `delete-statement` leaves alone: declarations of functions, classes and types, compound
# statements (their bodies hold statements of their own), words that continue an expression, and logging.
NOT_DELETED = frozenset({"function", "class", "async", "if", "for", "while", "do", "switch", "try", "catch", "finally",
                         "else", "case", "default", "with", "enum", "namespace", "module", "abstract", "in",
                         "instanceof", "as", "satisfies", "super", "console", "import", "export", "type", "interface",
                         "declare"})
DECLARATIONS = frozenset({"const", "let", "var"})
# Words that look like a callee before `(` and are not one, and calls `call-to-none` leaves alone (loading, logging).
NOT_CALLEES = frozenset({"if", "for", "while", "switch", "catch", "function", "return", "typeof", "await", "new",
                         "super", "import", "require", "with", "void", "delete", "yield", "throw", "case", "do", "else",
                         "in", "of", "instanceof", "console", "constructor"})
CONTROL_HEADERS = ("if", "for", "while")
# Words that may stand between a statement end and a method's name.
METHOD_MODIFIERS = frozenset({"async", "static", "public", "private", "protected", "get", "set", "override", "*"})
# Tokens after which a `{` in a return type opens an object type, not the function's body.
TYPE_CONTEXT = frozenset({":", "|", "&", "<", ",", "(", "[", "=>", "?", "extends", "keyof", "typeof", "is"})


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


class _Statements:
    """The statement operators of 0055 on the token stream. Without a parser, a statement is recognised only where the
    tokens leave no doubt: it starts a line right after `;`, `{` or `}`, directly inside braces (or at the top), and
    runs to a `;` with no line break outside brackets (where automatic semicolon insertion could end it sooner). Calls
    and function bodies are recognised the same way, narrowly. What this misses is fewer mutants; the cell's `--check`
    still guards the rest."""

    def __init__(self, toks: list[Token], skipped: set[int]) -> None:
        self.toks, self.skipped = toks, skipped
        self.pairs = matching(toks)
        self.inner: list[int] = []  # index of the innermost open bracket before each token, -1 at the top
        stack: list[int] = []
        for i, tok in enumerate(toks):
            if tok.kind == PUNCT and tok.text in ")]}" and stack and self.pairs.get(i) == stack[-1]:
                stack.pop()
            self.inner.append(stack[-1] if stack else -1)
            if tok.kind == PUNCT and tok.text in "([{" and i in self.pairs:
                stack.append(i)
        self.exports_names = any(t.is_("export") and i + 1 < len(toks) and toks[i + 1].is_("{")
                                 for i, t in enumerate(toks))

    def changes(self, lines: set[int]) -> list[tuple[int, str, int, int, str]]:
        """(token index, operator, start, end, replacement). `return-default` is kept when its function has a changed
        line, wherever its first statement is; the others only on `lines`."""
        out: list[tuple[int, str, int, int, str]] = []
        for i, tok in enumerate(self.toks):
            if i in self.skipped:
                continue
            if tok.line in lines:
                if (end := self._statement_end(i)) >= 0:
                    out.append((i, DELETE_STATEMENT, tok.start, self.toks[end].end, EMPTY_STATEMENT))
                if (close := self._call_end(i)) >= 0:
                    out.append((i, CALL_TO_NONE, tok.start, self.toks[close].end, UNDEFINED))
        out += self._return_defaults(lines)
        return out

    def _before(self, i: int) -> Token | None:
        return self.toks[i - 1] if i else None

    def _in_braces(self, i: int) -> bool:
        return self.inner[i] < 0 or self.toks[self.inner[i]].is_("{")

    def _starts_statement(self, i: int) -> bool:
        before = self._before(i)
        return (before is None or before.is_(*STATEMENT_ENDS)) and self._in_braces(i)

    def _statement_end(self, i: int) -> int:
        """Index of the `;` that ends a deletable statement starting at `i`, -1 when there is none."""
        toks, tok = self.toks, self.toks[i]
        before = self._before(i)
        if tok.kind != IDENT or tok.text in NOT_DELETED or not self._starts_statement(i) or \
                (before is not None and before.line == tok.line):
            return -1
        if i + 1 >= len(toks) or toks[i + 1].is_(":"):  # a label
            return -1
        if tok.is_("return") and not toks[i + 1].is_(";"):  # a returned value is the `return` operator's
            return -1
        if tok.text in DECLARATIONS and self.exports_names:  # `export { name }` of a deleted name does not parse
            return -1
        seen: set[str] = set()
        j = i
        while j < len(toks):
            t = toks[j]
            if t.kind == PUNCT and t.text in ")]}":
                return -1  # the enclosing block ends first: no `;` of its own
            if t.is_(";"):
                # A bare `name: Type;` is a declaration with no effect on its own (a field, a signature).
                return -1 if ":" in seen and "=" not in seen else j
            if t.is_("{") and toks[j - 1].is_(")"):
                return -1  # a function or method body: not an expression statement
            if t.kind == PUNCT:
                seen.add(t.text)
            last = self.pairs.get(j, j) if t.kind == PUNCT and t.text in "([{" else j
            if last + 1 < len(toks) and toks[last + 1].line != toks[last].line and not toks[last + 1].is_(";"):
                return -1  # a line break outside brackets: automatic semicolon insertion may end the statement here
            j = last + 1
        return -1

    def _call_end(self, i: int) -> int:
        """Index of the `)` of a call whose callee (a name or a dotted chain of names) starts at `i`, -1 when this is
        not one `call-to-none` replaces."""
        toks, tok = self.toks, self.toks[i]
        if tok.kind != IDENT or tok.text in NOT_CALLEES:
            return -1
        before = self._before(i)
        if before is not None and before.is_(".", "?.", "new", "@", "function"):
            return -1
        j = i
        while j + 2 < len(toks) and toks[j + 1].is_(".", "?.") and toks[j + 2].kind == IDENT:
            j += 2
        if j + 1 >= len(toks) or not toks[j + 1].is_("(") or j + 1 not in self.pairs:
            return -1
        close = self.pairs[j + 1]
        after = toks[close + 1] if close + 1 < len(toks) else None
        if after is not None and after.is_("{", "=>", ":"):
            return -1  # a function or method header, arrow parameters, or a return type
        whole = after is None or after.is_(";", "}") or after.line > toks[close].line
        if whole and self._is_statement_body(i - 1 if before is not None and before.is_("await") else i):
            return -1  # a whole expression statement is `delete-statement`'s
        if whole and before is not None and before.is_("return"):
            return -1  # the returned value is the `return` operator's
        return close

    def _is_statement_body(self, i: int) -> bool:
        """Whether an expression starting at `i` starts a statement: after a statement end, `else`, or the `)` of an
        `if`, `for` or `while` header."""
        before = self._before(i)
        if self._starts_statement(i) or (before is not None and before.is_("else")):
            return True
        if before is None or not before.is_(")") or i - 1 not in self.pairs:
            return False
        header = self._before(self.pairs[i - 1])
        return header is not None and header.is_(*CONTROL_HEADERS)

    def _body_after(self, close: int) -> int:
        """Index of the `{` that opens the body of a function whose parameter list closes at `close`, -1 if unsure."""
        toks = self.toks
        j = close + 1
        if j < len(toks) and toks[j].is_("{"):
            return j
        if j >= len(toks) or not toks[j].is_(":"):
            return -1
        j += 1
        while j < len(toks):
            t = toks[j]
            if t.is_("{"):
                if not toks[j - 1].is_(*TYPE_CONTEXT):
                    return j
                if j not in self.pairs:
                    return -1
                j = self.pairs[j] + 1
            elif t.is_("(", "["):
                if j not in self.pairs:
                    return -1
                j = self.pairs[j] + 1
            elif t.is_(";", "}", ")", "]", ",", "="):
                return -1
            else:
                j += 1
        return -1

    def _functions(self) -> list[tuple[int, int, int]]:
        """(header token, body `{`, body `}`) of every function declaration or expression, method and arrow function
        with a block body whose body the tokens show for sure."""
        toks, found = self.toks, []
        for i, tok in enumerate(toks):
            if i in self.skipped:
                continue
            body = -1
            if tok.is_("function"):
                j = i + 1
                while j < len(toks) and not toks[j].is_("(", "{", ";", "="):
                    j += 1
                if j < len(toks) and toks[j].is_("(") and j in self.pairs:
                    body = self._body_after(self.pairs[j])
            elif tok.is_("=>") and i + 1 < len(toks) and toks[i + 1].is_("{"):
                body = i + 1
            elif tok.kind == IDENT and tok.text not in NOT_CALLEES and i + 1 < len(toks) and toks[i + 1].is_("(") \
                    and i + 1 in self.pairs and self.inner[i] >= 0 and toks[self.inner[i]].is_("{"):
                k = i - 1  # back over the modifiers to where the member starts
                while k >= 0 and toks[k].is_(*METHOD_MODIFIERS):
                    k -= 1
                if k < 0 or toks[k].is_(*STATEMENT_ENDS, ","):
                    body = self._body_after(self.pairs[i + 1])
            if body >= 0 and body in self.pairs:
                found.append((i, body, self.pairs[body]))
        return found

    def _return_defaults(self, lines: set[int]) -> list[tuple[int, str, int, int, str]]:
        toks = self.toks
        functions = self._functions()
        returning: set[int] = set()  # body `{` of the functions with a `return <value>` of their own
        for r, tok in enumerate(toks):
            if tok.is_("return") and r not in self.skipped and r + 1 < len(toks) and \
                    not toks[r + 1].is_(";", "}") and toks[r + 1].line == tok.line:
                owners = [body for _, body, end in functions if body < r < end]
                if owners:
                    returning.add(max(owners))
        out = []
        for header, body, end in functions:
            first = body + 1
            if body in returning and first < end and lines.intersection(range(toks[header].line, toks[end].line + 1)):
                out.append((first, RETURN_DEFAULT, toks[first].start, toks[first].start, RETURN_UNDEFINED))
        return out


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
        for i, operator, start, end, new in _Statements(toks, skipped).changes(lines):
            mutated = text[:start] + new + text[end:]
            found.append(Mutant(path, toks[i].line, toks[i].column, operator, text[start:end], new, mutated))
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
        # `node --check` does not strip types (it parses a .ts file as plain script), so a typed mutant would look invalid
        # and a broken one in a module package could pass. The harness strips the types as Node's loader does and parses
        # the result as a module.
        return [NODE, "--disable-warning=ExperimentalWarning", CHECK_HARNESS, path]
