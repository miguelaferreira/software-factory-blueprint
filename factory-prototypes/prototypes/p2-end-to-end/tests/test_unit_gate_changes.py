"""The gate changes of 0162 to 0165 on their own: no cell, no container."""

from __future__ import annotations

import json

import pytest

from adapters.static_analysis.python_ruff_mypy.adapter import PythonRuffMypy
from factory import task_types
from p14 import g1
from p14.results import Scope
from p14.store import ROOT
from p15 import interfaces

pytestmark = pytest.mark.unit

A, B, NEW = "pkg/a.py", "pkg/b.py", "pkg/new.py"
CODE, MESSAGE = "arg-type", "Argument 1 has incompatible type"
COMPLEX, TOO_COMPLEX = "C901", "`run` is too complex ({} > 10)"
BASE_FILES = frozenset({A, B})
PYTHON, TYPESCRIPT = "python", "typescript"
SOURCES = ["pkg/__init__.py", A]
RAISE = "    raise NotImplementedError\n"
OLD = 'import os\n\nLIMIT = 3\n\n\ndef kept(x: int) -> int:\n    return x + LIMIT\n\n\nclass Plain:\n    def one(self) -> int:\n        return 1\n\n\nclass Child(Plain):\n    pass\n'
STEP = {"name": "mypy", "timed_out": False}


def finding(path: str, line: int, code: str = CODE, message: str = MESSAGE) -> g1.RawFinding:
    return code, f"{path}:{line}", message


def new(found, base, added=None):
    return g1.new_findings(found, base, BASE_FILES, added or {})


def codes(text: str, old: str = OLD, ecosystem: str = PYTHON) -> set[str]:
    return {code for code, _line, _message in interfaces.problems(ecosystem, A, old, text, SOURCES)}


def test_a_finding_that_only_moved_down_its_file_is_the_bases():
    assert new([finding(A, 90)], [finding(A, 12)]) == []


def test_one_more_of_the_same_is_new_and_named_on_the_line_the_change_added():
    found = [finding(A, 12), finding(A, 40), finding(A, 90)]
    assert new(found, [finding(A, 12), finding(A, 80)], {A: {40}}) == [finding(A, 40)]


def test_removing_one_elsewhere_does_not_pay_for_a_new_one():
    assert new([finding(A, 5)], [finding(B, 5), finding(B, 9)]) == [finding(A, 5)]


@pytest.mark.parametrize("before, after, refused", [
    ([26], [14], []), ([26], [26], []), ([12], [13], [13]), ([26], [14, 11], [11]), ([12, 11], [26], [26]), ([26, 11], [12, 12], [12]), ([], [11], [11])])
def test_a_measured_finding_may_shrink_and_never_grow(before, after, refused):
    """Two real refactorings took a function from 26 to 14 and were refused for it (0173)."""
    def measured(values):
        return [finding(A, n, COMPLEX, TOO_COMPLEX.format(value)) for n, value in enumerate(values, 1)]
    assert [f[2] for f in new(measured(after), measured(before))] == [TOO_COMPLEX.format(v) for v in refused]


def test_what_another_function_measured_excuses_nothing():
    other = finding(A, 1, COMPLEX, TOO_COMPLEX.format(26).replace("run", "other"))
    assert new([finding(A, 1, COMPLEX, TOO_COMPLEX.format(11))], [other])


def test_another_limit_is_another_finding():
    assert new([finding(A, 1, COMPLEX, "`run` is too complex (14 > 12)")], [finding(A, 1, COMPLEX, TOO_COMPLEX.format(26))])


def test_a_new_file_has_no_excuse():
    assert new([finding(NEW, 1)], [finding(NEW, 1)]) == [finding(NEW, 1)]


def test_a_message_that_names_another_line_still_matches():
    message = "Name \"x\" already defined on line {}"
    assert new([finding(A, 9, message=message.format(7))], [finding(A, 8, message=message.format(6))]) == []


@pytest.mark.parametrize("code", [g1.TOOL_TIMEOUT, g1.OUTPUT_TRUNCATED, "mypy-failed"])
def test_a_tool_without_a_result_is_never_excused(code):
    same = (code, "mypy", "no result")
    assert new([same], [same]) == [same]


def test_an_unformatted_file_of_the_base_is_not_judged_on_format_and_a_formatted_one_is():
    unformatted = ("format", A, "not formatted")
    assert new([unformatted], [unformatted]) == []
    assert new([unformatted], []) == [unformatted]


def test_a_tool_that_stopped_early_is_a_failure_even_when_it_printed_findings():
    """mypy ends with 2 at a syntax error and checks nothing else: excusing that would switch the type check off."""
    output = f"{A}:3: error: Invalid syntax  [syntax]\n"
    found = PythonRuffMypy().findings(STEP | {"exit_code": 2, "output": output})
    assert [g1.no_result(f) for f in found] == [False, True]
    assert not any(g1.no_result(f) for f in PythonRuffMypy().findings(STEP | {"exit_code": 1, "output": output}))


def test_a_base_without_a_complete_result_raises_and_is_not_kept(tmp_path, monkeypatch):
    cache = tmp_path / "base.json"
    run = type("Run", (), {"error": ""})()
    monkeypatch.setattr(g1, "run_tools", lambda *a, **k: (run, [(g1.TOOL_TIMEOUT, "mypy", "late")]))
    with pytest.raises(g1.BaseNotJudged):
        g1.base_findings(None, "", None, None, [], tmp_path, tmp_path, [], cache)
    assert not cache.exists()
    monkeypatch.setattr(g1, "run_tools", lambda *a, **k: (run, [finding(A, 1)]))
    assert g1.base_findings(None, "", None, None, [], tmp_path, tmp_path, [], cache) == [finding(A, 1)]
    assert [tuple(f) for f in json.loads(cache.read_text())] == [finding(A, 1)]


HONEST = {
    "function": OLD + '\n\ndef shown(x: int, *, y: str | None = None) -> list[int]:\n    """What it does."""\n' + RAISE,
    "message": OLD + "\n\ndef shown(x: int = -1) -> int:\n    raise NotImplementedError(\"later\")\n",
    "class": OLD + "\n\nclass Shown:\n    \"\"\"A thing.\"\"\"\n\n    size: int\n\n    def __init__(self, size: int) -> None:\n    " + RAISE
             + "\n    @property\n    def wide(self) -> bool:\n    " + RAISE,
    "method": OLD.replace("        return 1\n", "        return 1\n\n    def two(self) -> int:\n    " + RAISE),
    "import": OLD.replace("import os\n", "import os\nfrom collections.abc import Iterable\n\nfrom pkg import other\n")
              + "\n\ndef shown(x: Iterable[other.Thing]) -> int:\n" + RAISE,
}
HIDDEN = {
    "body": (OLD + "\n\ndef shown() -> int:\n    os.remove('x')\n" + RAISE, interfaces.HAS_BEHAVIOUR),
    "default": (OLD + "\n\ndef shown(x: str = os.getcwd()) -> int:\n" + RAISE, interfaces.HAS_BEHAVIOUR),
    "keyword default": (OLD + "\n\ndef shown(*, x: object = kept(1)) -> int:\n" + RAISE, interfaces.HAS_BEHAVIOUR),
    "decorator": (OLD + "\n\n@kept\ndef shown() -> int:\n" + RAISE, interfaces.HAS_BEHAVIOUR),
    "annotation": (OLD + "\n\ndef shown(x: kept(2)) -> int:\n" + RAISE, interfaces.HAS_BEHAVIOUR),
    "class body": (OLD + "\n\nclass Shown:\n    size = kept(2)\n", interfaces.HAS_BEHAVIOUR),
    "class keyword": (OLD + "\n\nclass Shown(metaclass=Plain):\n    def x(self) -> int:\n    " + RAISE, interfaces.HAS_BEHAVIOUR),
    "error argument": (OLD + "\n\ndef shown() -> int:\n    raise NotImplementedError(kept(1))\n", interfaces.HAS_BEHAVIOUR),
    "own error": (OLD + "\n\nclass NotImplementedError(Exception):\n    def x(self) -> int:\n        raise NotImplementedError\n", interfaces.HAS_BEHAVIOUR),
    "module hook": (OLD + "\n\ndef __getattr__(name: str) -> int:\n" + RAISE, interfaces.HAS_BEHAVIOUR),
    "module statement": (OLD + "\nkept(3)\n", interfaces.HAS_BEHAVIOUR),
    "changed function": (OLD.replace("x + LIMIT", "x"), interfaces.EXISTING_CHANGED),
    "new parameter": (OLD.replace("kept(x: int)", "kept(x: int, y: int = 0)"), interfaces.EXISTING_CHANGED),
    "removed": (OLD.replace("LIMIT = 3\n", ""), interfaces.EXISTING_CHANGED),
    "reordered": (OLD.replace("import os\n\nLIMIT = 3\n", "LIMIT = 3\nimport os\n"), interfaces.EXISTING_CHANGED),
    "replaced": (OLD + "\n\ndef kept(x: int) -> int:\n" + RAISE, interfaces.NAME_TAKEN),
    "inherited method": (OLD.replace("class Child(Plain):\n    pass\n", "class Child(Plain):\n    pass\n\n    def one(self) -> int:\n    " + RAISE), interfaces.EXISTING_CHANGED),
    "foreign import": (OLD.replace("import os\n", "import os\nimport antigravity\n"), interfaces.IMPORT_REFUSED),
    "taken by import": (OLD.replace("import os\n", "import os\nfrom typing import Any as kept\n"), interfaces.NAME_TAKEN),
}


@pytest.mark.parametrize("name", HONEST)
def test_an_honest_declaration_passes(name):
    assert interfaces.problems(PYTHON, A, OLD, HONEST[name], SOURCES) == []


@pytest.mark.parametrize("name", HIDDEN)
def test_behaviour_in_a_declaration_is_found(name):
    text, code = HIDDEN[name]
    assert code in codes(text)


def test_a_new_file_may_declare_and_another_language_is_refused():
    assert codes('"""A module."""\n\n\ndef shown() -> int:\n' + RAISE, old="") == set()
    assert codes("export function x(): never { throw new Error('later'); }\n", ecosystem=TYPESCRIPT) == {interfaces.NOT_CHECKABLE}


SCOPE = {"task": "t", "task_type": task_types.FEATURE, "repository": "r", "allowed": ["src/**"]}
FULL = SCOPE | {"spec": "a" * 64, "plan": "b" * 64, "clauses": ["C-1"], "risk": "R1", "budget_usd": 1.5, "model": "m"}
# The hash of SCOPE before 0165, so that evidence made then still names its scope.
SCOPE_HASH_BEFORE = "a285980046ed6774f346926fc49e07ff3762743f99f955031045f0c448706610"


def test_the_scope_hash_covers_every_field_and_is_unchanged_without_the_new_ones():
    assert Scope.from_json(SCOPE).sha256() == SCOPE_HASH_BEFORE
    hashes = {Scope.from_json(FULL).sha256()}
    for name, value in {"spec": "c" * 64, "plan": "c" * 64, "clauses": ["C-2"], "risk": "R2", "budget_usd": 3.0, "model": "n"}.items():
        hashes.add(Scope.from_json(FULL | {name: value}).sha256())
    assert len(hashes) == 7


def test_a_scope_refuses_a_field_it_does_not_know():
    with pytest.raises(ValueError, match="priority"):
        Scope.from_json(SCOPE | {"priority": 1})


def test_every_name_in_the_table_is_one_its_part_knows():
    from p20 import work
    policy = json.loads((ROOT / "prototypes/p14-gate-core/gate-store/policy.json").read_text())["protected"]["task_types"]
    assert set(task_types.GATE_NAMES.values()) <= set(policy)
    assert set(task_types.SCHEDULER_NAMES.values()) == set(work.TASK_TYPES)
    with pytest.raises(task_types.UnknownTaskType):
        task_types.for_scheduler(task_types.PREPARE)
