"""node:test files read with the token scanner, never run: manifest, perturbable sites and the reporter command
(0046, 0047)."""

from __future__ import annotations

import hashlib
import posixpath
import random
import re
from dataclasses import dataclass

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
from adapters.test_runner.ts_scan import IDENT, NUMBER, STRING, TEMPLATE, Token, matching, tokens
from adapters.interpreters import NODE

PRELOAD = "/factory/harness/node_preload.mjs"
REPORTER = "/factory/harness/node_reporter.mjs"
NAME_SEPARATOR = " > "
TEST_SUFFIXES = (".test.ts", ".test.mts", ".test.cts", ".test.js", ".test.mjs", ".test.cjs",
                 ".spec.ts", ".spec.mts", ".spec.js", ".spec.mjs")
TESTS = ("test", "it")
SUITES = ("describe", "suite")
MODIFIERS = ("only", "skip", "todo")
NOT_RUN = ("skip", "todo")
EQUALITY_METHODS = ("equal", "strictEqual", "deepEqual", "deepStrictEqual")
ENDS_EARLY = ("return", "throw")
PLAIN_INTEGER = re.compile(r"0|[1-9]\d*")
ESCAPE = re.compile(r"\\(u\{[^}]*\}|u.{0,4}|x.{0,2}|.)", re.S)
SIMPLE_ESCAPES = {"n": "\n", "t": "\t", "r": "\r"}


@dataclass(frozen=True)
class _Declaration:
    test_id: str
    ident: int  # token index of `test` / `it`
    open: int  # token index of the call's `(`
    close: int
    skipped: bool


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _value(literal: str) -> str:
    return ESCAPE.sub(lambda m: SIMPLE_ESCAPES.get(m[1], m[1]), literal[1:-1])


def _is(toks: list[Token], index: int, *texts: str) -> bool:
    return 0 <= index < len(toks) and toks[index].is_(*texts)


def _arguments(toks: list[Token], pairs: dict[int, int], open_: int) -> list[tuple[int, int]]:
    """Token ranges [first, end) of a call's arguments, split on the commas that belong to the call itself."""
    inside = (toks[open_].paren + 1, toks[open_].brace, toks[open_].bracket)
    ranges, first = [], open_ + 1
    for i in range(open_ + 1, pairs[open_]):
        if toks[i].is_(",") and (toks[i].paren, toks[i].brace, toks[i].bracket) == inside:
            ranges.append((first, i))
            first = i + 1
    if first < pairs[open_]:  # a trailing comma leaves nothing behind it
        ranges.append((first, pairs[open_]))
    return ranges


def _declarations(path: str, toks: list[Token], pairs: dict[int, int]) -> tuple[list[_Declaration], list[tuple[str, str]]]:
    """The file's tests with their ids. A test inside a `describe` callback is named under it; anything declared inside
    a test's own call is a subtest of that test and no id of its own."""
    found: list[_Declaration] = []
    problems: list[tuple[str, str]] = []
    enclosing: list[tuple[bool, str, int, bool]] = []  # (is a suite, name, index of its `)`, skipped)
    for i, tok in enumerate(toks):
        while enclosing and i > enclosing[-1][2]:
            enclosing.pop()
        if tok.kind != IDENT or tok.text not in TESTS + SUITES or _is(toks, i - 1, ".", "function"):
            continue
        open_, modifier = i + 1, ""
        if _is(toks, open_, ".") and _is(toks, open_ + 1, *MODIFIERS):
            open_, modifier = open_ + 2, toks[open_ + 1].text
        if not _is(toks, open_, "(") or open_ not in pairs or _is(toks, pairs[open_] + 1, "{"):
            continue  # not a call: a mention, or a method or function that happens to have the name
        if any(not is_suite for is_suite, *_ in enclosing):
            continue
        close, first = pairs[open_], toks[open_ + 1]
        is_suite = tok.text in SUITES
        skipped = modifier in NOT_RUN or any(entry[3] for entry in enclosing)
        static = (first.kind == STRING or (first.kind == TEMPLATE and first.static)) and \
            (open_ + 2 == close or _is(toks, open_ + 2, ","))
        if not static:
            problems.append((MANIFEST_NOT_STATIC, f"{path}:{tok.line}: a test name that is not a plain string"))
            enclosing.append((is_suite, "", close, skipped))
            continue
        name = _value(first.text)
        if not is_suite:
            found.append(_Declaration(NAME_SEPARATOR.join([*(entry[1] for entry in enclosing), name]), i, open_, close, skipped))
        enclosing.append((is_suite, name, close, skipped))
    return found, problems


class NodeTest:
    name = "node:test"
    ecosystem = "typescript"

    def is_test_file(self, path: str) -> bool:
        return posixpath.basename(path).endswith(TEST_SUFFIXES)

    def manifest(self, path: str, text: str) -> FileManifest:
        try:
            toks = tokens(text)
        except ValueError as exc:
            return FileManifest(path, (), {}, _sha(text), ((MANIFEST_UNPARSEABLE, f"{path}: {exc}"),))
        declarations, problems = _declarations(path, toks, matching(toks))
        ids: list[str] = []
        bodies: dict[str, str] = {}
        shared, at = [], 0
        for d in declarations:
            start, end = toks[d.ident].start, toks[d.close].end
            shared.append(text[at:start])
            at = end
            if d.test_id in bodies:
                problems.append((DUPLICATE_TEST_ID, d.test_id))
                continue
            ids.append(d.test_id)
            bodies[d.test_id] = _sha(text[start:end])
        shared.append(text[at:])
        return FileManifest(path, tuple(ids), bodies, _sha("".join(shared)), tuple(problems))

    def sites(self, path: str, text: str) -> list[Site]:
        try:
            toks = tokens(text)
        except ValueError:
            return []
        pairs = matching(toks)
        found: list[Site] = []
        for d in _declarations(path, toks, pairs)[0]:
            if d.skipped:
                continue
            for start, end, kind in self._test_sites(toks, pairs, d):
                found.append(Site(path, d.test_id, toks[start].line, toks[start].start, toks[end].end, kind))
        return found

    @staticmethod
    def _test_sites(toks: list[Token], pairs: dict[int, int], d: _Declaration) -> list[tuple[int, int, str]]:
        """(first token, last token, kind) of each site. Only statements directly in the callback's block count, and
        none below a statement that can end the test early (0047 point 2). A statement is recognised by what stands
        before it (`{`, `;` or `}`): code that leans on automatic semicolons offers no site, which is the safe side."""
        arguments = _arguments(toks, pairs, d.open)
        callback = arguments[1] if len(arguments) > 1 else None
        if callback and _is(toks, callback[0], "{") and pairs.get(callback[0]) == callback[1] - 1:  # an options object
            if any(t.is_(*NOT_RUN) for t in toks[callback[0]:callback[1]]):
                return []
            callback = arguments[2] if len(arguments) > 2 else None
        if not callback or not _is(toks, callback[1] - 1, "}") or callback[1] - 1 not in pairs:
            return []
        end = callback[1] - 1
        body = pairs[end]
        if body <= callback[0] or not _is(toks, body - 1, "=>", ")"):
            return []
        level = (toks[body].paren, toks[body].brace + 1, toks[body].bracket)
        spans: list[tuple[int, int, str]] = []
        for i in range(body + 1, end):
            tok = toks[i]
            if (tok.paren, tok.brace, tok.bracket) != level or tok.kind != IDENT:
                continue
            if (tok.text in ENDS_EARLY and not _is(toks, i - 1, ".")) or \
                    (tok.text in NOT_RUN and _is(toks, i - 1, ".") and _is(toks, i + 1, "(")):
                break
            if tok.text != "assert" or not (i - 1 == body or _is(toks, i - 1, ";", "}")):
                continue
            open_ = i + 3 if _is(toks, i + 1, ".") else i + 1
            if not _is(toks, open_, "(") or open_ not in pairs:
                continue
            arguments = _arguments(toks, pairs, open_)
            if open_ == i + 3 and toks[i + 2].is_(*EQUALITY_METHODS) and len(arguments) in (2, 3):
                first, after = arguments[1]
                literal = toks[first]
                kind = KIND_STRING if literal.kind == STRING else \
                    KIND_INTEGER if literal.kind == NUMBER and PLAIN_INTEGER.fullmatch(literal.text) else ""
                if after - first == 1 and kind:
                    spans.append((first, first, kind))
            elif (open_ == i + 1 or toks[i + 2].is_("ok")) and len(arguments) == 1:
                spans.append((arguments[0][0], arguments[0][1] - 1, KIND_TRUTH))
        return spans

    def perturb(self, text: str, site: Site, rng: random.Random) -> str:
        old = text[site.start:site.end]
        if site.kind == KIND_STRING and len(old) >= 2 and old[0] in "'\"" and old[-1] == old[0]:
            inner = old[1:-1]
            escaped = {i for m in ESCAPE.finditer(inner) for i in range(m.start(), m.end())}
            positions = [i for i, c in enumerate(inner) if c.isalnum() and i not in escaped]
            if positions:
                at = rng.choice(positions)
                inner = inner[:at] + different_character(inner[at], rng) + inner[at + 1:]
            else:
                inner += "x"
            new = old[0] + inner + old[0]
        elif site.kind == KIND_INTEGER and PLAIN_INTEGER.fullmatch(old):
            new = str(int(old) + rng.choice(INTEGER_OFFSETS))
        elif site.kind == KIND_TRUTH and old:
            new = f"!({old})"
        else:
            raise ValueError(f"no {site.kind} site at {site.path}:{site.line}")
        return text[:site.start] + new + text[site.end:]

    def synthetic(self, must_pass: bool, rng: random.Random) -> tuple[str, str, str]:
        first, second = rng.sample(WORDS, 2)
        name = f"{rng.choice(WORDS)} {rng.choice(WORDS)}"
        actual = rng.randrange(2, 1000)
        expected = actual if must_pass else actual + rng.choice(INTEGER_OFFSETS)
        text = ('import { test } from "node:test";\nimport assert from "node:assert/strict";\n\n'
                f'test("{name}", () => {{\n  assert.equal({actual}, {expected});\n}});\n')
        return f"{first}-{second}.test.ts", text, name

    def argv(self, path: str) -> list[str]:
        return [NODE, "--experimental-strip-types", "--disable-warning=ExperimentalWarning", "--import", PRELOAD,
                f"--test-reporter={REPORTER}", "--test-reporter-destination=stdout", path]

    def env(self) -> dict[str, str]:
        return {}
