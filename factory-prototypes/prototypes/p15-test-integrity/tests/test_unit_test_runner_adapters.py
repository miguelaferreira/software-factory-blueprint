"""The test-runner adapters read test files without running them: manifest, sites, perturbations (0046, 0047)."""

from __future__ import annotations

import ast
import hashlib
import random

import pytest

from adapters.interpreters import PYTHON
from adapters.test_runner.codes import (
    DUPLICATE_TEST_ID,
    KIND_INTEGER,
    KIND_STRING,
    KIND_TRUTH,
    MANIFEST_NOT_STATIC,
    MANIFEST_UNPARSEABLE,
)
from adapters.test_runner.node_test.adapter import NAME_SEPARATOR, PRELOAD, REPORTER, NodeTest
from adapters.test_runner.python_unittest.adapter import HARNESS, PythonUnittest
from adapters.test_runner.ts_scan import IDENT, PUNCT, REGEX, STRING, TEMPLATE, tokens

pytestmark = pytest.mark.unit

PY_PATH = "tests/test_slug.py"
TS_PATH = "tests/slug.test.ts"
SEEDS = range(20)

PY_INHERITANCE = '''import unittest
from unittest import TestCase


class RoundTripMixin:
    def test_round_trip(self):
        self.assertEqual(self.decode(self.encode("a")), "a")


class Base(unittest.TestCase):
    def test_base(self):
        self.assertTrue(True)

    async def test_async(self):
        pass

    def helper(self):
        return 1


class Child(RoundTripMixin, Base):
    def test_child(self):
        self.assertEqual(1, 1)

    def test_base(self):
        self.assertFalse(False)


class Plain(TestCase):
    def test_plain(self):
        pass
'''
PY_INHERITANCE_IDS = ("Base.test_base", "Base.test_async", "Child.test_child", "Child.test_base", "Child.test_round_trip",
                      "Child.test_async", "Plain.test_plain")

PY_SITES = '''import unittest


class SlugTest(unittest.TestCase):
    def test_string(self):
        """Ünïcödé — the columns ast reports are bytes."""
        name = "çé"; self.assertEqual(slug(name), "ce-ünï")

    def test_integer(self):
        self.assertEqual(41, count("é"), msg="count")

    def test_truth(self):
        self.assertTrue(valid("a"))
        self.assertFalse(valid(""))

    def test_nested(self):
        if ready():
            self.assertEqual(slug("a"), "a")
        for item in items():
            self.assertEqual(item, 1)
        with self.subTest():
            self.assertTrue(item)

    def test_after_return(self):
        self.assertEqual(first(), "one")
        return
        self.assertEqual(second(), "two")

    @unittest.skip("later")
    def test_skipped(self):
        self.assertEqual(slug("a"), "a")

    def test_not_perturbable(self):
        self.assertEqual(slug("a"), other)
        self.assertEqual("a", "b")
        self.assertEqual(raw(), r"a\\d")
        self.assertEqual(data(), b"bytes")
        self.assertEqual(flag(), True)
'''
PY_STRING_ID, PY_INTEGER_ID, PY_TRUTH_ID, PY_RETURN_ID = ("SlugTest.test_string", "SlugTest.test_integer",
                                                          "SlugTest.test_truth", "SlugTest.test_after_return")

TS_NESTED = '''import { describe, it, test } from "node:test";
import assert from "node:assert/strict";

// test("in a comment", () => {});
const text = 'test("in a string", () => {})';

test("top level", async (t) => {
  await t.test("subtest of t", () => {});
  test("subtest with the global", () => {});
});

describe("slug", () => {
  it("punctuation", () => {
    assert.equal(slug("a, b"), "a-b");
  });
  describe('inner', () => {
    it.skip(`quoted \\`name\\``, () => {});
  });
});

test.skip("skipped", () => {});
'''
TS_TOP, TS_SUITE, TS_PUNCTUATION, TS_SKIPPED = "top level", "slug", "punctuation", "skipped"
TS_NESTED_IDS = (TS_TOP, NAME_SEPARATOR.join([TS_SUITE, TS_PUNCTUATION]),
                 NAME_SEPARATOR.join([TS_SUITE, "inner", "quoted `name`"]), TS_SKIPPED)

TS_SITES = '''import { test } from "node:test";
import assert from "node:assert/strict";

test("string", () => {
  const name = "çé"; assert.equal(slug(name), "ce-ünï");
});

test("integer", { timeout: 100 }, async function () {
  assert.strictEqual(count([1, 2], "é"), 41, "count");
});

test("truth", () => {
  assert.ok(valid("a", 1));
  assert(valid("b"));
});

test("nested", () => {
  if (ready()) {
    assert.equal(slug("a"), "a");
  }
  items().forEach((item) => {
    assert.equal(item, 1);
  });
});

test("after return", () => {
  assert.deepStrictEqual(first(), "one");
  if (done()) return;
  assert.equal(second(), "two");
});

test.skip("skipped by name", () => {
  assert.equal(slug("a"), "a");
});

test("skipped by option", { skip: true }, () => {
  assert.equal(slug("a"), "a");
});

test("not perturbable", () => {
  assert.equal(slug("a"), other);
  assert.equal(slug("a"), -1);
  assert.equal(slug("a"), `a`);
  assert.notEqual(slug("a"), "b");
});
'''
TS_STRING_ID, TS_INTEGER_ID, TS_TRUTH_ID, TS_RETURN_ID = "string", "integer", "truth", "after return"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def by_test(sites: list) -> dict[str, list]:
    grouped: dict[str, list] = {}
    for site in sites:
        grouped.setdefault(site.test_id, []).append(site)
    return grouped


# --- unittest ---------------------------------------------------------------------------------------------------------


def test_python_test_files_follow_unittest_discovery() -> None:
    runner = PythonUnittest()
    assert [runner.is_test_file(p) for p in (PY_PATH, "test_a.py", "tests/helpers.py", "tests/test_data.json")] == \
        [True, True, False, False]


def test_python_manifest_resolves_bases_and_mixins_inside_the_file() -> None:
    manifest = PythonUnittest().manifest(PY_PATH, PY_INHERITANCE)
    assert manifest.ids == PY_INHERITANCE_IDS
    assert manifest.problems == ()
    assert set(manifest.bodies) == set(PY_INHERITANCE_IDS)
    assert manifest.bodies["Child.test_async"] == manifest.bodies["Base.test_async"] == sha("async def test_async(self):\n        pass")
    assert manifest.bodies["Child.test_base"] != manifest.bodies["Base.test_base"]


def test_python_manifest_shared_hash_moves_with_helpers_and_not_with_test_bodies() -> None:
    runner = PythonUnittest()
    original = runner.manifest(PY_PATH, PY_INHERITANCE)
    body_changed = runner.manifest(PY_PATH, PY_INHERITANCE.replace("self.assertEqual(1, 1)", "self.assertEqual(2, 2)"))
    helper_changed = runner.manifest(PY_PATH, PY_INHERITANCE.replace("return 1", "return 2"))
    assert body_changed.shared == original.shared
    assert body_changed.bodies["Child.test_child"] != original.bodies["Child.test_child"]
    assert helper_changed.shared != original.shared
    assert helper_changed.bodies == original.bodies


def test_python_manifest_reports_a_duplicate_id() -> None:
    text = "import unittest\n\nclass A(unittest.TestCase):\n    def test_x(self): pass\n    def test_x(self): pass\n"
    manifest = PythonUnittest().manifest(PY_PATH, text)
    assert manifest.ids == ("A.test_x",)
    assert manifest.problems == ((DUPLICATE_TEST_ID, "A.test_x"),)


def test_python_manifest_reports_an_unparseable_file() -> None:
    manifest = PythonUnittest().manifest(PY_PATH, "class A(:\n")
    assert manifest.ids == ()
    assert [code for code, _ in manifest.problems] == [MANIFEST_UNPARSEABLE]


@pytest.mark.parametrize("text", [
    "import unittest\nfrom shared import CommonTests\n\nclass A(CommonTests, unittest.TestCase):\n    def test_x(self): pass\n",
    "from shared import CommonTests\n\nclass A(CommonTests):\n    def test_x(self): pass\n",
    "import unittest\n\ndef load_tests(loader, tests, pattern):\n    return tests\n",
])
def test_python_manifest_is_not_static_when_tests_come_from_elsewhere(text: str) -> None:
    assert [code for code, _ in PythonUnittest().manifest(PY_PATH, text).problems] == [MANIFEST_NOT_STATIC]


def test_python_helper_classes_and_unused_mixins_are_no_problem_and_no_id() -> None:
    text = "import unittest\n\nclass Boom(Exception):\n    pass\n\nclass Mixin:\n    def test_x(self): pass\n"
    manifest = PythonUnittest().manifest(PY_PATH, text)
    assert (manifest.ids, manifest.problems) == ((), ())


def test_python_sites_are_top_level_assertions_only() -> None:
    sites = by_test(PythonUnittest().sites(PY_PATH, PY_SITES))
    assert {test_id: [s.kind for s in found] for test_id, found in sites.items()} == {
        PY_STRING_ID: [KIND_STRING], PY_INTEGER_ID: [KIND_INTEGER], PY_TRUTH_ID: [KIND_TRUTH, KIND_TRUTH],
        PY_RETURN_ID: [KIND_STRING]}
    assert [PY_SITES[s.start:s.end] for s in sites[PY_TRUTH_ID]] == ["assertTrue", "assertFalse"]
    assert PY_SITES[sites[PY_RETURN_ID][0].start:sites[PY_RETURN_ID][0].end] == '"one"'


def test_python_site_offsets_are_characters_after_non_ascii_text() -> None:
    sites = by_test(PythonUnittest().sites(PY_PATH, PY_SITES))
    string, integer = sites[PY_STRING_ID][0], sites[PY_INTEGER_ID][0]
    assert PY_SITES[string.start:string.end] == '"ce-ünï"'
    assert PY_SITES[integer.start:integer.end] == "41"
    assert string.line == PY_SITES[:string.start].count("\n") + 1


@pytest.mark.parametrize("seed", SEEDS)
def test_python_perturbations_change_one_value_and_still_parse(seed: int) -> None:
    runner = PythonUnittest()
    for site in runner.sites(PY_PATH, PY_SITES):
        perturbed = runner.perturb(PY_SITES, site, random.Random(seed))
        assert perturbed == runner.perturb(PY_SITES, site, random.Random(seed))
        assert perturbed != PY_SITES
        ast.parse(perturbed)
        end = site.end + len(perturbed) - len(PY_SITES)
        assert (perturbed[:site.start], perturbed[end:]) == (PY_SITES[:site.start], PY_SITES[site.end:])
        old, new = PY_SITES[site.start:site.end], perturbed[site.start:end]
        if site.kind == KIND_TRUTH:
            assert {old, new} == {"assertTrue", "assertFalse"}
        else:
            old_value, new_value = ast.literal_eval(old), ast.literal_eval(new)
            assert type(new_value) is type(old_value)
            assert new_value != old_value
        if site.kind == KIND_STRING:
            assert len(new_value) == len(old_value)
            assert sum(a != b for a, b in zip(old_value, new_value)) == 1
            assert new[0] == old[0]


def test_python_perturbation_keeps_a_quote_inside_the_literal() -> None:
    text = "import unittest\n\nclass A(unittest.TestCase):\n    def test_x(self):\n        self.assertEqual(f(), \"it's\")\n"
    runner = PythonUnittest()
    (site,) = runner.sites(PY_PATH, text)
    for seed in SEEDS:
        perturbed = runner.perturb(text, site, random.Random(seed))
        new = ast.literal_eval(perturbed[site.start:site.end + len(perturbed) - len(text)])
        assert len(new) == 4
        assert new != "it's"


JOINED = "import unittest\n\nclass A(unittest.TestCase):\n    def test_x(self):\n        self.assertEqual(\n            f(),\n            %s,\n        )\n"


@pytest.mark.parametrize("pieces, changed", [
    ("'one'\n            \"two\"", "'one'"), ("''\n            'it\"s'", "'it\"s'")])
def test_python_strings_joined_side_by_side_are_one_site_and_only_one_piece_changes(pieces: str, changed: str) -> None:
    """How a formatter writes a long expected value. No line may move."""
    text, runner = JOINED % pieces, PythonUnittest()
    (site,) = runner.sites(PY_PATH, text)
    assert (site.kind, text[site.start:site.end]) == (KIND_STRING, changed)
    for seed in SEEDS:
        perturbed = runner.perturb(text, site, random.Random(seed))
        assert perturbed != text
        assert perturbed.count("\n") == text.count("\n")


@pytest.mark.parametrize("pieces", ["'one' f'two'", "'one'  # why\n            'two'", "b'one' b'two'", "'' ''"])
def test_python_other_joined_literals_are_no_site(pieces: str) -> None:
    assert PythonUnittest().sites(PY_PATH, JOINED % pieces) == []


@pytest.mark.parametrize("must_pass", [True, False])
def test_python_synthetic_file_is_a_test_file_with_its_id(must_pass: bool) -> None:
    runner = PythonUnittest()
    name, text, local_id = runner.synthetic(must_pass, random.Random(7))
    assert runner.is_test_file(name)
    assert runner.manifest(name, text).ids == (local_id,)
    assert runner.manifest(name, text).problems == ()
    call = next(n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Call) and len(n.args) == 2)
    actual, expected = (ast.literal_eval(a) for a in call.args)
    assert (actual == expected) is must_pass
    assert (name, text, local_id) == runner.synthetic(must_pass, random.Random(7))


def test_python_command_names_the_harness_before_the_file() -> None:
    runner = PythonUnittest()
    assert runner.argv(PY_PATH) == [PYTHON, HARNESS, PY_PATH]
    assert runner.env()["PYTHONDONTWRITEBYTECODE"] == "1"


# --- the scanner ------------------------------------------------------------------------------------------------------


def test_scanner_keeps_comments_strings_templates_and_regexes_out_of_the_tokens() -> None:
    text = "const r = /a+b[/]/g; // x + y\n/* a - b */ let s = 'p + q', t = `u * ${v + `w`} }`, d = a / b / c;\n"
    toks = tokens(text)
    assert [t.text for t in toks if t.kind == REGEX] == ["/a+b[/]/g"]
    assert [t.text for t in toks if t.kind == STRING] == ["'p + q'"]
    assert [(t.text, t.static) for t in toks if t.kind == TEMPLATE] == [("`u * ${v + `w`} }`", False)]
    assert [t.text for t in toks if t.kind == PUNCT and t.text in "+-*/"] == ["/", "/"]
    assert all(text[t.start:t.end] == t.text for t in toks)
    assert [(t.line, t.column) for t in toks if t.text == "let"] == [(2, 12)]


def test_scanner_reports_depths_before_each_token_and_longest_punctuators() -> None:
    toks = tokens("f(a, [b, {c: 1}]) >>>= x !== 0x1F_n ?? 1.5e3;")
    depths = {t.text: (t.paren, t.brace, t.bracket) for t in toks}
    assert (depths["("], depths["a"], depths["b"], depths["c"], depths[")"], depths["x"]) == \
        ((0, 0, 0), (1, 0, 0), (1, 0, 1), (1, 1, 1), (1, 0, 0), (0, 0, 0))
    assert [t.text for t in toks if t.kind == PUNCT and len(t.text) > 1] == [">>>=", "!==", "??"]
    assert [t.kind for t in toks if t.text in ("f", "0x1F_n", "1.5e3")] == [IDENT, "number", "number"]


@pytest.mark.parametrize("text", ["const a = 'open;\n", "/* open", "const t = `open ${a}"])
def test_scanner_refuses_unterminated_text(text: str) -> None:
    with pytest.raises(ValueError):
        tokens(text)


# --- node:test --------------------------------------------------------------------------------------------------------


def test_node_test_files_are_recognised_by_suffix() -> None:
    runner = NodeTest()
    assert [runner.is_test_file(p) for p in (TS_PATH, "a.spec.mjs", "src/slug.ts", "src/test.ts")] == [True, True, False, False]


def test_node_manifest_names_tests_under_their_suites_and_ignores_subtests() -> None:
    manifest = NodeTest().manifest(TS_PATH, TS_NESTED)
    assert manifest.ids == TS_NESTED_IDS
    assert manifest.problems == ()
    assert manifest.bodies[TS_SKIPPED] == sha('test.skip("skipped", () => {})')


def test_node_manifest_shared_hash_moves_with_helpers_and_not_with_test_bodies() -> None:
    runner = NodeTest()
    original = runner.manifest(TS_PATH, TS_NESTED)
    body_changed = runner.manifest(TS_PATH, TS_NESTED.replace('"a-b"', '"a_b"'))
    helper_changed = runner.manifest(TS_PATH, TS_NESTED.replace("const text", "const other"))
    assert body_changed.shared == original.shared
    assert body_changed.bodies != original.bodies
    assert (helper_changed.shared != original.shared, helper_changed.bodies) == (True, original.bodies)


@pytest.mark.parametrize("text", [
    "test(`slug ${kind}`, () => {});\n",
    "test(name, () => {});\n",
    'test("a" + suffix, () => {});\n',
    'describe(title, () => { it("x", () => {}); });\n',
])
def test_node_manifest_is_not_static_when_a_name_is_computed(text: str) -> None:
    problems = NodeTest().manifest(TS_PATH, text).problems
    assert problems == ((MANIFEST_NOT_STATIC, f"{TS_PATH}:1: a test name that is not a plain string"),)


def test_node_manifest_reports_duplicates_and_unparseable_files() -> None:
    runner = NodeTest()
    duplicate = runner.manifest(TS_PATH, 'test("a", () => {});\ntest("a", () => {});\n')
    assert (duplicate.ids, duplicate.problems) == (("a",), ((DUPLICATE_TEST_ID, "a"),))
    broken = runner.manifest(TS_PATH, 'test("a, () => {});\n')
    assert (broken.ids, [code for code, _ in broken.problems]) == ((), [MANIFEST_UNPARSEABLE])


def test_node_sites_are_top_level_assertions_only() -> None:
    sites = by_test(NodeTest().sites(TS_PATH, TS_SITES))
    assert {test_id: [s.kind for s in found] for test_id, found in sites.items()} == {
        TS_STRING_ID: [KIND_STRING], TS_INTEGER_ID: [KIND_INTEGER], TS_TRUTH_ID: [KIND_TRUTH, KIND_TRUTH],
        TS_RETURN_ID: [KIND_STRING]}
    assert [TS_SITES[s.start:s.end] for found in sites.values() for s in found] == \
        ['"ce-ünï"', "41", 'valid("a", 1)', 'valid("b")', '"one"']
    assert all(s.line == TS_SITES[:s.start].count("\n") + 1 for found in sites.values() for s in found)


@pytest.mark.parametrize("seed", SEEDS)
def test_node_perturbations_change_one_value(seed: int) -> None:
    runner = NodeTest()
    for site in runner.sites(TS_PATH, TS_SITES):
        perturbed = runner.perturb(TS_SITES, site, random.Random(seed))
        assert perturbed == runner.perturb(TS_SITES, site, random.Random(seed))
        end = site.end + len(perturbed) - len(TS_SITES)
        assert (perturbed[:site.start], perturbed[end:]) == (TS_SITES[:site.start], TS_SITES[site.end:])
        old, new = TS_SITES[site.start:site.end], perturbed[site.start:end]
        if site.kind == KIND_TRUTH:
            assert new == f"!({old})"
        elif site.kind == KIND_INTEGER:
            assert 0 < abs(int(new) - int(old)) <= 3
        else:
            assert (new[0], new[-1], len(new)) == (old[0], old[-1], len(old))
            assert sum(a != b for a, b in zip(old, new)) == 1
        assert [t.kind for t in tokens(perturbed)].count(STRING) == [t.kind for t in tokens(TS_SITES)].count(STRING)


def test_node_string_perturbation_leaves_escapes_alone() -> None:
    text = 'test("a", () => {\n  assert.equal(f(), "\\n\\u0041-");\n});\n'
    runner = NodeTest()
    (site,) = runner.sites(TS_PATH, text)
    assert runner.perturb(text, site, random.Random(1)) == text.replace('-"', '-x"')


@pytest.mark.parametrize("must_pass", [True, False])
def test_node_synthetic_file_is_a_test_file_with_its_id(must_pass: bool) -> None:
    runner = NodeTest()
    name, text, local_id = runner.synthetic(must_pass, random.Random(7))
    assert runner.is_test_file(name)
    assert (runner.manifest(name, text).ids, runner.manifest(name, text).problems) == ((local_id,), ())
    (site,) = runner.sites(name, text)
    actual = int(text[:site.start].rsplit("(", 1)[1].rstrip(", "))
    assert (actual == int(text[site.start:site.end])) is must_pass


def test_node_command_loads_the_factory_preload_and_reporter() -> None:
    argv = NodeTest().argv(TS_PATH)
    assert argv[-1] == TS_PATH
    assert argv[argv.index("--import") + 1] == PRELOAD
    assert f"--test-reporter={REPORTER}" in argv
    assert NodeTest().env() == {}
