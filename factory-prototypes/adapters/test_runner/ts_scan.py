"""A token scanner for TypeScript and JavaScript source.

It is not a parser. It finds the tokens that are outside comments, strings, template literals and regex literals, with
the nesting depth of each, which is what the node:test manifest (0046) and the token mutator (0050) need: both must
never mistake text inside a string or a comment for code.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass

IDENT, NUMBER, STRING, TEMPLATE, PUNCT, REGEX = "ident", "number", "string", "template", "punct", "regex"
# Longest first, so that `>>>=` is one token and not four.
PUNCTUATORS = (">>>=", "===", "!==", "**=", "<<=", ">>=", ">>>", "...", "&&=", "||=", "??=", "&&", "||", "??", "?.", "==",
               "!=", "<=", ">=", "=>", "++", "--", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "**", "<<", ">>")
# After one of these a `/` starts a regex, not a division.
REGEX_KEYWORDS = frozenset({"return", "typeof", "case", "in", "of", "delete", "void", "throw", "new"})
NUMBER_PATTERN = re.compile(
    r"0[xX][\da-fA-F_]+n?|0[bB][01_]+n?|0[oO][0-7_]+n?|(?:\d[\d_]*(?:\.[\d_]*)?|\.\d[\d_]*)(?:[eE][+-]?\d+)?n?")
OPENERS = {"(": ")", "[": "]", "{": "}"}


@dataclass(frozen=True)
class Token:
    """`paren`, `brace` and `bracket` are the depths before the token itself is applied: an opening `(` and the first
    token inside it differ by one. `static` is False only for a template literal with a `${...}` substitution."""

    kind: str
    text: str
    start: int
    end: int
    line: int  # 1-based
    column: int  # 0-based
    paren: int
    brace: int
    bracket: int
    static: bool = True

    def is_(self, *texts: str) -> bool:
        """Whether this is one of these punctuators or words (never true for a string that merely spells one)."""
        return self.kind in (PUNCT, IDENT) and self.text in texts


def _string_end(text: str, start: int) -> int:
    at = start + 1
    while at < len(text):
        if text[at] == "\\":
            at += 2
        elif text[at] == text[start]:
            return at + 1
        elif text[at] == "\n":
            break
        else:
            at += 1
    raise ValueError(f"unterminated string at offset {start}")


def _template_end(text: str, start: int) -> tuple[int, bool]:
    at, static = start + 1, True
    while at < len(text):
        if text[at] == "\\":
            at += 2
        elif text[at] == "`":
            return at + 1, static
        elif text.startswith("${", at):
            at, static = _substitution_end(text, at + 2), False
        else:
            at += 1
    raise ValueError(f"unterminated template literal at offset {start}")


def _substitution_end(text: str, start: int) -> int:
    """The offset after the `}` that closes a `${`: braces, strings, templates and comments inside are skipped."""
    at, depth = start, 1
    while at < len(text):
        c = text[at]
        if c in "'\"":
            at = _string_end(text, at)
        elif c == "`":
            at = _template_end(text, at)[0]
        elif text.startswith("//", at):
            at = _line_end(text, at)
        elif text.startswith("/*", at):
            at = _comment_end(text, at)
        else:
            depth += (c == "{") - (c == "}")
            at += 1
            if depth == 0:
                return at
    raise ValueError(f"unterminated template substitution at offset {start}")


def _line_end(text: str, start: int) -> int:
    end = text.find("\n", start)
    return len(text) if end < 0 else end


def _comment_end(text: str, start: int) -> int:
    end = text.find("*/", start + 2)
    if end < 0:
        raise ValueError(f"unterminated comment at offset {start}")
    return end + 2


def _regex_end(text: str, start: int) -> int:
    """The offset after a regex literal that starts here, 0 when the line holds none (then the `/` is a division: the
    guess from the previous token is wrong after `x++`, for one)."""
    at, in_class = start + 1, False
    while at < len(text) and text[at] != "\n":
        c = text[at]
        if c == "\\":
            at += 2
            continue
        if c == "/" and not in_class:
            at += 1
            while at < len(text) and text[at].isalpha():
                at += 1
            return at
        in_class = c == "[" or (in_class and c != "]")
        at += 1
    return 0


def tokens(text: str) -> list[Token]:
    """Every token of `text` in order. Raises ValueError on an unterminated string, comment or template literal."""
    out: list[Token] = []
    starts = [0, *(m.end() for m in re.finditer("\n", text))]
    depth = {"(": 0, "{": 0, "[": 0}
    at = _line_end(text, 0) if text.startswith("#!") else 0

    def add(kind: str, end: int, static: bool = True) -> int:
        line = bisect.bisect_right(starts, at)
        out.append(Token(kind, text[at:end], at, end, line, at - starts[line - 1], depth["("], depth["{"], depth["["], static))
        return end

    while at < len(text):
        c = text[at]
        previous = out[-1] if out else None
        if c.isspace():
            at += 1
        elif text.startswith("//", at):
            at = _line_end(text, at)
        elif text.startswith("/*", at):
            at = _comment_end(text, at)
        elif c in "'\"":
            at = add(STRING, _string_end(text, at))
        elif c == "`":
            at = add(TEMPLATE, *_template_end(text, at))
        elif c == "/" and _regex_may_start(previous) and (end := _regex_end(text, at)):
            at = add(REGEX, end)
        elif (c.isdigit() or (c == "." and text[at + 1:at + 2].isdigit())) and (m := NUMBER_PATTERN.match(text, at)):
            at = add(NUMBER, m.end())
        elif c.isalpha() or c in "$_":
            end = at + 1
            while end < len(text) and (text[end].isalnum() or text[end] in "$_"):
                end += 1
            at = add(IDENT, end)
        else:
            punct = next((p for p in PUNCTUATORS if text.startswith(p, at)), c)
            at = add(PUNCT, at + len(punct))
            if punct in OPENERS:
                depth[punct] += 1
            elif punct in OPENERS.values():
                opener = next(o for o, closer in OPENERS.items() if closer == punct)
                depth[opener] -= 1
    return out


def _regex_may_start(previous: Token | None) -> bool:
    if previous is None:
        return True
    if previous.kind == PUNCT:
        return previous.text not in (")", "]", "}")
    return previous.kind == IDENT and previous.text in REGEX_KEYWORDS


def matching(toks: list[Token]) -> dict[int, int]:
    """Index of the partner of every bracket token that has one, in both directions."""
    pairs: dict[int, int] = {}
    stack: list[int] = []
    for i, tok in enumerate(toks):
        if tok.kind != PUNCT:
            continue
        if tok.text in OPENERS:
            stack.append(i)
        elif tok.text in OPENERS.values() and stack and OPENERS[toks[stack[-1]].text] == tok.text:
            pairs[i] = stack.pop()
            pairs[pairs[i]] = i
    return pairs
