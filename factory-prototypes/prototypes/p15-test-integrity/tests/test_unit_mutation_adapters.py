"""The mutators turn changed lines into single-change mutants and leave types, logs and docstrings alone (0050)."""

from __future__ import annotations

import ast

import pytest

from adapters.mutation.operators import ARITHMETIC, BOOLEAN, COMPARISON, CONSTANT, NOOP_COMMENT, NOOP_STATEMENT, RETURN
from adapters.mutation.python_ast.adapter import NOOP_COMMENT_LINE as PY_COMMENT
from adapters.mutation.python_ast.adapter import NOOP_STATEMENT_LINE as PY_STATEMENT
from adapters.mutation.python_ast.adapter import PythonAstMutator
from adapters.mutation.typescript_tokens.adapter import NOOP_COMMENT_LINE as TS_COMMENT
from adapters.mutation.typescript_tokens.adapter import NOOP_STATEMENT_LINE as TS_STATEMENT
from adapters.mutation.typescript_tokens.adapter import TypeScriptTokenMutator

pytestmark = pytest.mark.unit

PY_PATH = "src/slug.py"
TS_PATH = "src/slug.ts"
ONE_LINE = {1}


def changes(mutants: list) -> set[tuple[str, str]]:
    """(operator, the changed line) of each mutant: what a reader of a survivor's finding would see."""
    return {(m.operator, m.text.splitlines()[m.line - 1]) for m in mutants}


def all_lines(text: str) -> set[int]:
    return set(range(1, text.count("\n") + 2))


# --- Python -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("line", "expected"), [
    ("ok = a == b", {(COMPARISON, "ok = a != b")}),
    ("ok = (a) <= (b)", {(COMPARISON, "ok = (a) < (b)")}),
    ("ok = a > b", {(COMPARISON, "ok = a >= b")}),
    ("ok = a is b or a in c or a == None", {(BOOLEAN, "ok = a is b and a in c or a == None")}),
    ("n = a + b", {(ARITHMETIC, "n = a - b")}),
    ("n = a * b", {(ARITHMETIC, "n = a / b")}),
    ("n = a // b % c ** d", set()),
    ("s = 'a' + b", {(CONSTANT, 's = "" + b')}),
    ("ok = a and b", {(BOOLEAN, "ok = a or b")}),
    ("ok = not (a or b)", {(BOOLEAN, "ok = (a or b)"), (BOOLEAN, "ok = not (a and b)")}),
    ("ok = True", {(CONSTANT, "ok = False")}),
    ("n = 41", {(CONSTANT, "n = 42")}),
    ("s = 'é' if x else ''", {(CONSTANT, 's = "" if x else \'\'')}),
    ("x = None", set()),
])
def test_python_operators_on_one_line(line: str, expected: set) -> None:
    assert changes(PythonAstMutator().mutants(PY_PATH, line + "\n", ONE_LINE)) == expected


def test_python_return_value_becomes_none() -> None:
    text = "def f(a):\n    if a:\n        return\n    return (a,\n            a)\n"
    mutants = PythonAstMutator().mutants(PY_PATH, text, all_lines(text))
    assert [(m.operator, m.line, m.column, m.original, m.mutated) for m in mutants] == [(RETURN, 4, 11, "(a,\n            a)", "None")]
    assert mutants[0].text == "def f(a):\n    if a:\n        return\n    return None\n"


def test_python_mutant_positions_are_characters_after_non_ascii_text() -> None:
    text = 'label = "é"; total = count + 1\n'
    mutants = PythonAstMutator().mutants(PY_PATH, text, ONE_LINE)
    assert [(m.column, m.operator, m.original, m.mutated) for m in mutants] == \
        [(8, CONSTANT, '"é"', '""'), (27, ARITHMETIC, "+", "-"), (29, CONSTANT, "1", "2")]
    assert mutants[1].text == 'label = "é"; total = count - 1\n'


def test_python_docstrings_annotations_logs_and_loop_bounds_are_left_alone() -> None:
    text = '''"""Module 1 + 1."""
import logging

__all__ = ["f"]
logger = logging.getLogger(__name__)


class C:
    """Class."""

    limit: "int" = 3

    def f(self, a: "list[int]" = None) -> "tuple[int, str]":
        """Function."""
        print("value", a + 1)
        logging.info("n=%d", a * 2)
        self.logger.debug("x" if a == 1 else "y")
        for i in range(len(a) - 1):
            pass
        return f"{a + 1} items"
'''
    mutants = PythonAstMutator().mutants(PY_PATH, text, all_lines(text))
    assert changes(mutants) == {(CONSTANT, '    limit: "int" = 4'), (RETURN, "        return None")}


def test_python_mutants_are_scoped_to_the_lines_asked_for_and_all_parse() -> None:
    text = "def f(a, b):\n    if a < b and not b:\n        return a * 2 + 1\n    return b == 'x'\n"
    mutator = PythonAstMutator()
    everything = mutator.mutants(PY_PATH, text, all_lines(text))
    assert {m.line for m in everything} == {2, 3, 4}
    assert [m for m in everything if m.line == 3] == mutator.mutants(PY_PATH, text, {3})
    assert mutator.mutants(PY_PATH, text, {1}) == []
    assert everything == sorted(everything, key=lambda m: (m.line, m.column, m.operator))
    for mutant in everything:
        ast.parse(mutant.text)
        assert mutant.text != text
        assert text.splitlines()[mutant.line - 1][mutant.column:].startswith(mutant.original)


def test_python_unparseable_source_has_no_mutants_and_no_executable_lines() -> None:
    mutator = PythonAstMutator()
    assert (mutator.mutants(PY_PATH, "def f(:\n", ONE_LINE), mutator.executable_lines(PY_PATH, "def f(:\n")) == ([], set())


def test_python_noops_append_a_comment_and_a_statement() -> None:
    text = "x = 1"
    comment, statement = PythonAstMutator().noops(PY_PATH, text)
    assert (comment.operator, comment.text, comment.line) == (NOOP_COMMENT, text + "\n" + PY_COMMENT, 2)
    assert (statement.operator, statement.text, statement.mutated) == (NOOP_STATEMENT, text + "\n" + PY_STATEMENT, PY_STATEMENT)
    assert ast.dump(ast.parse(comment.text)) == ast.dump(ast.parse(text))


def test_python_executable_lines_are_statements_without_docstrings() -> None:
    text = '"""Doc."""\n\ndef f(a):\n    """Doc."""\n    # a comment\n    b = (a +\n         1)\n    return b\n'
    assert PythonAstMutator().executable_lines(PY_PATH, text) == {3, 6, 8}


def test_python_source_excludes_tests_and_the_mutator_needs_no_check_command() -> None:
    mutator = PythonAstMutator()
    paths = (PY_PATH, "slug.py", "src/test_slug.py", "tests/helpers.py", "pkg/test/data.py", "conftest.py", "src/slug.ts")
    assert [mutator.is_source(p) for p in paths] == [True, True, False, False, False, False, False]
    assert mutator.check_argv(PY_PATH) == []


# --- TypeScript -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("line", "expected"), [
    ("const ok = a === b;", {(COMPARISON, "const ok = a !== b;")}),
    ("const ok = a != b;", {(COMPARISON, "const ok = a == b;")}),
    ("const ok = a < b;", {(COMPARISON, "const ok = a <= b;")}),
    ("const ok = a >= b;", {(COMPARISON, "const ok = a > b;")}),
    ("const xs: Array<string> = new Map<string, Set<number>>();", set()),
    ("const n = a + b;", {(ARITHMETIC, "const n = a - b;")}),
    ("const n = f(a) * -b;", {(ARITHMETIC, "const n = f(a) / -b;")}),
    ("const n = +a; i++; --j;", set()),
    ("const r = /a+b/g; // x + y", set()),
    ("const ok = a && b;", {(BOOLEAN, "const ok = a || b;")}),
    ("const ok = !done(x!);", {(BOOLEAN, "const ok = done(x!);")}),
    ("const ok = true;", {(CONSTANT, "const ok = false;")}),
    ("const n = 41;", {(CONSTANT, "const n = 42;")}),
    ("const s = 'é';", {(CONSTANT, 'const s = "";')}),
    ("const o = { 'key': x, kind: y as 'a' | 'b' };", set()),
    ("const m = require('node:fs'); const t = `a + ${b}`; const e = '';", set()),
])
def test_typescript_operators_on_one_line(line: str, expected: set) -> None:
    assert changes(TypeScriptTokenMutator().mutants(TS_PATH, line + "\n", ONE_LINE)) == expected


def test_typescript_return_value_becomes_undefined() -> None:
    text = "function f(a) {\n  if (a) return;\n  return g(a, {\n    b,\n  });\n}\nconst h = () => { return a }\n"
    mutants = TypeScriptTokenMutator().mutants(TS_PATH, text, all_lines(text))
    assert [(m.operator, m.line, m.column, m.original, m.mutated) for m in mutants] == \
        [(RETURN, 3, 9, "g(a, {\n    b,\n  })", "undefined")]
    assert mutants[0].text == "function f(a) {\n  if (a) return;\n  return undefined;\n}\nconst h = () => { return a }\n"


def test_typescript_imports_and_type_declarations_are_left_alone() -> None:
    text = '''import { a } from "./a.ts";
import {
  b,
} from "./b.ts";
export type Kind = "x" | "y";
interface Options {
  retries: 3;
  mode: "fast";
}
declare const VERSION: "1";
export * from "./c.ts";
const loaded = await import("./d.ts");
export const limit = 3;
'''
    mutator = TypeScriptTokenMutator()
    assert changes(mutator.mutants(TS_PATH, text, all_lines(text))) == {(CONSTANT, "export const limit = 4;")}
    assert mutator.executable_lines(TS_PATH, text) == {11, 12, 13}


def test_typescript_mutants_are_scoped_to_the_lines_asked_for_and_sorted() -> None:
    text = "export function f(a: number, b: string) {\n  if (a < 1 && !b) {\n    return a * 2 + 1;\n  }\n  return b === 'x';\n}\n"
    mutator = TypeScriptTokenMutator()
    everything = mutator.mutants(TS_PATH, text, all_lines(text))
    assert {m.line for m in everything} == {2, 3, 5}
    assert [m for m in everything if m.line == 3] == mutator.mutants(TS_PATH, text, {3})
    assert sorted(m.operator for m in everything if m.line == 3) == [ARITHMETIC, ARITHMETIC, CONSTANT, CONSTANT, RETURN]
    assert everything == sorted(everything, key=lambda m: (m.line, m.column, m.operator))
    for mutant in everything:
        assert mutant.text != text
        assert text.splitlines()[mutant.line - 1][mutant.column:].startswith(mutant.original)


def test_typescript_unterminated_source_has_no_mutants() -> None:
    mutator = TypeScriptTokenMutator()
    assert (mutator.mutants(TS_PATH, "const a = 'x;\n", ONE_LINE), mutator.executable_lines(TS_PATH, "/* open")) == ([], set())


def test_typescript_noops_append_a_comment_and_an_empty_statement() -> None:
    text = "const x = 1;\n"
    comment, statement = TypeScriptTokenMutator().noops(TS_PATH, text)
    assert (comment.operator, comment.text, comment.line, comment.column) == (NOOP_COMMENT, text + TS_COMMENT, 2, 0)
    assert (statement.operator, statement.text, statement.original) == (NOOP_STATEMENT, text + TS_STATEMENT, "")


def test_typescript_executable_lines_hold_code() -> None:
    text = "// a comment\nconst a = f(\n  1,\n);\n\ntype T = string;\nfunction g() {\n  return a;\n}\n"
    assert TypeScriptTokenMutator().executable_lines(TS_PATH, text) == {2, 3, 7, 8}


def test_typescript_source_excludes_tests_declarations_and_dependencies() -> None:
    mutator = TypeScriptTokenMutator()
    paths = (TS_PATH, "lib/a.mjs", "src/slug.test.ts", "src/types.d.ts", "tests/helper.ts", "node_modules/x/index.js", "a.py")
    assert [mutator.is_source(p) for p in paths] == [True, True, False, False, False, False, False]
    assert mutator.check_argv(TS_PATH)[-2:] == ["--check", TS_PATH]
