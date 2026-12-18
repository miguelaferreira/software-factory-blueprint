"""The mutators turn changed lines into single-change mutants and leave types, logs and docstrings alone (0050), and
give statement-level mutants to code written only with calls, lookups and assignments (0055)."""

from __future__ import annotations

import ast

import pytest

from adapters.interpreters import NODE
from adapters.mutation.operators import (ARITHMETIC, BOOLEAN, CALL_TO_NONE, COMPARISON, CONSTANT, DELETE_STATEMENT,
                                         NOOP_COMMENT, NOOP_STATEMENT, RETURN, RETURN_DEFAULT)
from adapters.mutation.python_ast.adapter import NONE, PASS, RETURN_NONE
from adapters.mutation.python_ast.adapter import NOOP_COMMENT_LINE as PY_COMMENT
from adapters.mutation.python_ast.adapter import NOOP_STATEMENT_LINE as PY_STATEMENT
from adapters.mutation.python_ast.adapter import PythonAstMutator
from adapters.mutation.typescript_tokens.adapter import CHECK_HARNESS
from adapters.mutation.typescript_tokens.adapter import EMPTY_STATEMENT, RETURN_UNDEFINED, UNDEFINED
from adapters.mutation.typescript_tokens.adapter import NOOP_COMMENT_LINE as TS_COMMENT
from adapters.mutation.typescript_tokens.adapter import NOOP_STATEMENT_LINE as TS_STATEMENT
from adapters.mutation.typescript_tokens.adapter import TypeScriptTokenMutator

pytestmark = pytest.mark.unit

PY_PATH = "src/slug.py"
TS_PATH = "src/slug.ts"
ONE_LINE = {1}
STATEMENT_OPERATORS = frozenset({DELETE_STATEMENT, RETURN_DEFAULT, CALL_TO_NONE})


def changes(mutants: list) -> set[tuple[str, str]]:
    """(operator, the changed line) of each mutant: what a reader of a survivor's finding would see."""
    return {(m.operator, m.text.splitlines()[m.line - 1]) for m in mutants}


def expression_mutants(mutants: list) -> list:
    """The mutants of 0050's expression operators only, for the tests that pin those down."""
    return [m for m in mutants if m.operator not in STATEMENT_OPERATORS]


def described(mutants: list, operator: str) -> list[tuple[int, int, str, str]]:
    """(line, column, original, mutated) of the mutants of one operator."""
    return [(m.line, m.column, m.original, m.mutated) for m in mutants if m.operator == operator]


def all_lines(text: str) -> set[int]:
    return set(range(1, text.count("\n") + 2))


# --- Python -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("line", "expected"), [
    ("ok = a == b", {(COMPARISON, "ok = a != b")}),
    ("ok = (a) <= (b)", {(COMPARISON, "ok = (a) < (b)")}),
    ("ok = a > b", {(COMPARISON, "ok = a >= b")}),
    ("ok = a is b or a in c or a == None", {(BOOLEAN, "ok = a is b and a in c or a == None"),
                                            (COMPARISON, "ok = a is not b or a in c or a == None")}),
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
    assert changes(expression_mutants(PythonAstMutator().mutants(PY_PATH, line + "\n", ONE_LINE))) == expected


def test_python_return_value_becomes_none() -> None:
    text = "def f(a):\n    if a:\n        return\n    return (a,\n            a)\n"
    mutants = expression_mutants(PythonAstMutator().mutants(PY_PATH, text, all_lines(text)))
    assert [(m.operator, m.line, m.column, m.original, m.mutated) for m in mutants] == [(RETURN, 4, 11, "(a,\n            a)", "None")]
    assert mutants[0].text == "def f(a):\n    if a:\n        return\n    return None\n"


def test_python_mutant_positions_are_characters_after_non_ascii_text() -> None:
    text = 'label = "é"; total = count + 1\n'
    mutants = expression_mutants(PythonAstMutator().mutants(PY_PATH, text, ONE_LINE))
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
    # The statement operators leave the same things alone: only the class attribute can go, and `f` returns a value.
    assert changes(mutants) == {(CONSTANT, '    limit: "int" = 4'), (RETURN, "        return None"),
                                (DELETE_STATEMENT, "    pass"), (RETURN_DEFAULT, "        return None")}


def test_python_mutants_are_scoped_to_the_lines_asked_for_and_all_parse() -> None:
    text = "def f(a, b):\n    if a < b and not b:\n        return a * 2 + 1\n    return b == 'x'\n"
    mutator = PythonAstMutator()
    everything = mutator.mutants(PY_PATH, text, all_lines(text))
    assert {m.line for m in everything} == {2, 3, 4}
    # return-default goes with the function, not the line: it is the one mutant outside the lines asked for.
    assert [m for m in everything if m.line == 3] == \
        [m for m in mutator.mutants(PY_PATH, text, {3}) if m.operator != RETURN_DEFAULT]
    assert [m.operator for m in mutator.mutants(PY_PATH, text, {1})] == [RETURN_DEFAULT]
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


# Code written only with calls, lookups, augmented assignment and `is`: 0050's operators had nothing to change here.
CALLS_AND_LOOKUPS = """import operator

RULES = {"upper": str.upper, "lower": str.lower}


def apply(kind, text):
    return RULES[kind](text)


def same(a, b):
    return operator.eq(a, b)


def accumulate(steps, scale):
    total = 0
    total += sum(steps)
    total *= scale
    return total


def describe(x, seen):
    if x is None:
        return "nothing"
    seen.append(x)
    label = str(x)
    return label


async def fetch(client, url):
    response = await client.get(url)
    response.raise_for_status()
    return response.body
"""
CALLS_AND_LOOKUPS_BODIES = {3, 7, 11, 15, 16, 17, 18, 22, 23, 24, 25, 26, 30, 31, 32}


def test_python_code_of_calls_and_lookups_gets_a_mutant_on_every_changed_line_and_every_mutant_parses() -> None:
    mutator = PythonAstMutator()
    mutants = mutator.mutants(PY_PATH, CALLS_AND_LOOKUPS, CALLS_AND_LOOKUPS_BODIES)
    assert CALLS_AND_LOOKUPS_BODIES <= mutator.executable_lines(PY_PATH, CALLS_AND_LOOKUPS)
    assert CALLS_AND_LOOKUPS_BODIES <= {m.line for m in mutants}
    assert {m.operator for m in mutants} >= {DELETE_STATEMENT, RETURN_DEFAULT, CALL_TO_NONE, COMPARISON, ARITHMETIC}
    for mutant in mutants:
        ast.parse(mutant.text)
        # One place changed: the text is the candidate with `original` swapped for `mutated` at (line, column).
        lines = CALLS_AND_LOOKUPS.splitlines(keepends=True)
        at = sum(len(line) for line in lines[:mutant.line - 1]) + mutant.column
        assert CALLS_AND_LOOKUPS[at:at + len(mutant.original)] == mutant.original
        assert mutant.text == CALLS_AND_LOOKUPS[:at] + mutant.mutated + CALLS_AND_LOOKUPS[at + len(mutant.original):]
    assert len({m.text for m in mutants}) == len(mutants)


@pytest.mark.parametrize(("line", "expected"), [
    ("if x is None: y = 1", {(COMPARISON, "if x is not None: y = 1"), (CONSTANT, "if x is None: y = 2"),
                             (DELETE_STATEMENT, "if x is None: pass")}),
    ("ok = a is not b", {(COMPARISON, "ok = a is b"), (DELETE_STATEMENT, PASS)}),
    ("total += step", {(ARITHMETIC, "total -= step"), (DELETE_STATEMENT, PASS)}),
    ("total -= step", {(ARITHMETIC, "total += step"), (DELETE_STATEMENT, PASS)}),
    ("total *= step", {(ARITHMETIC, "total /= step"), (DELETE_STATEMENT, PASS)}),
    ("total /= step", {(ARITHMETIC, "total *= step"), (DELETE_STATEMENT, PASS)}),
    ("total //= step", {(DELETE_STATEMENT, PASS)}),
    ("ok = operator.eq(a, b)", {(CALL_TO_NONE, f"ok = {NONE}"), (DELETE_STATEMENT, PASS)}),
    ("out = RULES[kind](text)", {(CALL_TO_NONE, f"out = {NONE}"), (DELETE_STATEMENT, PASS)}),
    ("out = f(g(a))", {(CALL_TO_NONE, f"out = {NONE}"), (CALL_TO_NONE, f"out = f({NONE})"), (DELETE_STATEMENT, PASS)}),
    ("send(a)", {(DELETE_STATEMENT, PASS)}),
    ("a = 1; send(a)", {(CONSTANT, "a = 2; send(a)"), (DELETE_STATEMENT, "pass; send(a)"),
                        (DELETE_STATEMENT, "a = 1; pass")}),
    ("raise ValueError(a)", {(CALL_TO_NONE, f"raise {NONE}"), (DELETE_STATEMENT, PASS)}),
    ("print(f(a)); logging.info(g(a)); logger.debug(h(a))", set()),
    ("for i in range(len(a)): pass", set()),
    ("import os; pass; global g", set()),
    ('"""A docstring."""', set()),
    ("x: int", set()),
])
def test_python_statement_and_identity_operators_on_one_line(line: str, expected: set) -> None:
    mutants = PythonAstMutator().mutants(PY_PATH, line + "\n", ONE_LINE)
    assert changes(mutants) == expected
    for mutant in mutants:
        ast.parse(mutant.text)


def test_python_delete_statement_keeps_the_indentation_of_a_statement_over_several_lines() -> None:
    text = "def f(a):\n    if a:\n        send(a,\n             a)\n"
    mutants = PythonAstMutator().mutants(PY_PATH, text, {3})
    assert described(mutants, DELETE_STATEMENT) == [(3, 8, "send(a,\n             a)", PASS)]
    assert mutants[0].text == f"def f(a):\n    if a:\n        {PASS}\n"


RETURNING_FUNCTIONS = '''def f(a):
    """Doc."""
    b = g(a)
    return b


def h(a): return k(a)


def no_value(a):
    send(a)

    def inner():
        return a
    return


async def coroutine(a):
    """Doc."""
    if a:
        return await g(a)
'''


def test_python_return_default_goes_first_after_the_docstring_of_functions_that_return_a_value() -> None:
    text = RETURNING_FUNCTIONS
    mutants = [m for m in PythonAstMutator().mutants(PY_PATH, text, all_lines(text)) if m.operator == RETURN_DEFAULT]
    assert [(m.line, m.column, m.original) for m in mutants] == [(3, 4, ""), (7, 10, ""), (14, 8, ""), (20, 4, "")]
    assert mutants[0].text.startswith(f'def f(a):\n    """Doc."""\n    {RETURN_NONE}\n    b = g(a)\n')
    assert f"def h(a): {RETURN_NONE}; return k(a)\n" in mutants[1].text
    assert f"    def inner():\n        {RETURN_NONE}\n        return a\n" in mutants[2].text
    assert f'    """Doc."""\n    {RETURN_NONE}\n    if a:\n' in mutants[3].text


def test_python_return_default_needs_a_changed_line_in_the_function() -> None:
    text = "def f(a):\n    return a\n\n\ndef g(a):\n    return a\n"
    mutants = PythonAstMutator().mutants(PY_PATH, text, {6})
    assert described(mutants, RETURN_DEFAULT) == [(6, 4, "", f"{RETURN_NONE}\n    ")]


def test_python_call_to_none_leaves_statements_returns_and_decorators_to_other_operators() -> None:
    text = "@cache(size())\ndef f(a):\n    send(a)\n    await_ = g(a)\n    return h(a)\n"
    mutants = PythonAstMutator().mutants(PY_PATH, text, all_lines(text))
    assert described(mutants, CALL_TO_NONE) == [(4, 13, "g(a)", NONE)]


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
    assert changes(expression_mutants(TypeScriptTokenMutator().mutants(TS_PATH, line + "\n", ONE_LINE))) == expected


def test_typescript_return_value_becomes_undefined() -> None:
    text = "function f(a) {\n  if (a) return;\n  return g(a, {\n    b,\n  });\n}\nconst h = () => { return a }\n"
    mutants = expression_mutants(TypeScriptTokenMutator().mutants(TS_PATH, text, all_lines(text)))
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
    # Only the dynamic import's statement can go: imports, exports and type declarations are not statements to delete.
    assert changes(mutator.mutants(TS_PATH, text, all_lines(text))) == {(CONSTANT, "export const limit = 4;"),
                                                                       (DELETE_STATEMENT, EMPTY_STATEMENT)}
    assert mutator.executable_lines(TS_PATH, text) == {11, 12, 13}


def test_typescript_mutants_are_scoped_to_the_lines_asked_for_and_sorted() -> None:
    text = "export function f(a: number, b: string) {\n  if (a < 1 && !b) {\n    return a * 2 + 1;\n  }\n  return b === 'x';\n}\n"
    mutator = TypeScriptTokenMutator()
    everything = expression_mutants(mutator.mutants(TS_PATH, text, all_lines(text)))
    assert {m.line for m in everything} == {2, 3, 5}
    assert [m for m in everything if m.line == 3] == expression_mutants(mutator.mutants(TS_PATH, text, {3}))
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
    assert mutator.check_argv(TS_PATH)[-2:] == [CHECK_HARNESS, TS_PATH], "types stripped before the syntax check"
    assert mutator.check_argv(TS_PATH)[0] == NODE


@pytest.mark.parametrize(("text", "expected"), [
    ("function f(a) {\n  send(a);\n  total += a;\n  return;\n}\n",
     ["function f(a) {\n  ;\n  total += a;\n  return;\n}\n",
      "function f(a) {\n  send(a);\n  ;\n  return;\n}\n",
      "function f(a) {\n  send(a);\n  total += a;\n  ;\n}\n"]),
    ("const done = await run(\n  a,\n);\n", [";\n"]),
    ("const f = (a: number) => {\n  return a;\n};\n", [";\n"]),
    ("class C {\n  n = 1;\n  private m: number;\n}\n", ["class C {\n  ;\n  private m: number;\n}\n"]),
    ("switch (k) {\n  case 1:\n    go(k);\n    break;\n}\n", ["switch (k) {\n  case 1:\n    go(k);\n    ;\n}\n"]),
])
def test_typescript_delete_statement_replaces_a_whole_statement_by_an_empty_one(text: str, expected: list) -> None:
    mutants = TypeScriptTokenMutator().mutants(TS_PATH, text, all_lines(text))
    assert [m.text for m in mutants if m.operator == DELETE_STATEMENT] == expected
    assert {m.mutated for m in mutants if m.operator == DELETE_STATEMENT} <= {EMPTY_STATEMENT}


@pytest.mark.parametrize("text", [
    "let a = 1\nsend(a)\n",  # no `;`: where automatic semicolon insertion ends the statement is the parser's knowledge
    "promise\n  .then(f)\n  .catch(g);\n",  # a line break outside brackets
    "if (a) {\n}\nfor (const x of xs) {\n}\nouter: while (a) {\n}\n",
    "function f(a) {\n}\nclass C {\n  m(a) {\n  }\n}\n",
    "export const a = 1;\nexport { a };\nconst b = 2;\n",  # deleting `b` is fine, but `export { b }` would not parse
    "console.log(a);\nreturn a;\nif (a) send(a);\n",
])
def test_typescript_delete_statement_leaves_alone_what_the_tokens_cannot_vouch_for(text: str) -> None:
    mutants = TypeScriptTokenMutator().mutants(TS_PATH, text, all_lines(text))
    assert [m for m in mutants if m.operator == DELETE_STATEMENT] == []


TS_FUNCTIONS = """export function total(xs: number[]): { sum: number } {
  const sum = add(xs);
  return { sum };
}
class Store {
  async load(id: string): Promise<Item | undefined> {
    return this.items.get(id);
  }
  clear() {
    this.items.clear();
  }
}
const pick = (a, b) => {
  if (a) return a;
  return b;
};
"""


def test_typescript_return_default_goes_first_in_functions_methods_and_arrows_that_return_a_value() -> None:
    mutants = [m for m in TypeScriptTokenMutator().mutants(TS_PATH, TS_FUNCTIONS, all_lines(TS_FUNCTIONS))
               if m.operator == RETURN_DEFAULT]
    assert [(m.line, m.column, m.original, m.mutated) for m in mutants] == \
        [(2, 2, "", RETURN_UNDEFINED), (7, 4, "", RETURN_UNDEFINED), (14, 2, "", RETURN_UNDEFINED)]
    assert [m.text.splitlines()[m.line - 1] for m in mutants] == [
        f"  {RETURN_UNDEFINED}const sum = add(xs);", f"    {RETURN_UNDEFINED}return this.items.get(id);",
        f"  {RETURN_UNDEFINED}if (a) return a;"]


def test_typescript_return_default_needs_a_changed_line_in_the_function() -> None:
    mutants = TypeScriptTokenMutator().mutants(TS_PATH, TS_FUNCTIONS, {15})
    assert [(m.line, m.operator) for m in mutants if m.operator == RETURN_DEFAULT] == [(14, RETURN_DEFAULT)]


@pytest.mark.parametrize(("line", "expected"), [
    ("const ok = eq(a, b);", {"const ok = undefined;"}),
    ("const out = RULES.pick(kind)(text);", {"const out = undefined(text);"}),
    ("const n = f(g(a)) + 1;", {"const n = undefined + 1;", "const n = f(undefined) + 1;"}),
    ("const m = this.items.get(id) ?? fallback();",
     {"const m = undefined ?? fallback();", "const m = this.items.get(id) ?? undefined;"}),
    ("send(a);", set()),  # a whole expression statement is delete-statement's
    ("await send(a);", set()),
    ("return f(a);", set()),  # the return operator's
    ("console.log(f);", set()),
    ("const c = new Thing(a);", set()),
    ("const m = require('x');", set()),
    ("if (ok(a)) { go(); }", {"if (undefined) { go(); }"}),
])
def test_typescript_call_to_none_replaces_a_call_by_undefined(line: str, expected: set) -> None:
    mutants = TypeScriptTokenMutator().mutants(TS_PATH, line + "\n", ONE_LINE)
    assert {m.text.rstrip("\n") for m in mutants if m.operator == CALL_TO_NONE} == expected
    assert {m.mutated for m in mutants if m.operator == CALL_TO_NONE} <= {UNDEFINED}


def test_typescript_call_to_none_leaves_function_and_method_headers_alone() -> None:
    text = "function f(a): number {\n  return 1;\n}\nclass C {\n  m(a) {\n  }\n}\nconst g = async (a) => a;\n"
    mutants = TypeScriptTokenMutator().mutants(TS_PATH, text, all_lines(text))
    assert [m for m in mutants if m.operator == CALL_TO_NONE] == []
