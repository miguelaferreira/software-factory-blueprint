"""The text an agent gets with a task. Made from the spec by fixed rules; nothing here was written by a model.

What it holds: the clauses with their examples, what is out of scope, the paths, what a task of this type must do, how to
run the checks, and after a rejection the codes and places of the findings (0167). What it never holds: a reference, a
held-out example, a finding's message, or a word of the try before.
"""

from __future__ import annotations

import re

from factory import task_types as types
from p14.results import Finding
from p2 import gap, repos, specs
from p2.router import OUT_OF_BUDGET, OUT_OF_TIME, OUT_OF_TURNS

CHECK = "/factory/checks/check"  # the gates' own tools on the files named, as G1 runs them
MAX_FINDINGS = 40
CUTS = {OUT_OF_BUDGET: "budget", OUT_OF_TURNS: "number of steps", OUT_OF_TIME: "time"}
_PLACE = re.compile(r"[A-Za-z0-9_./:\-]{1,160}")

RULES: dict[str, tuple[str, ...]] = {
    types.INTERFACE: (
        "Declare the interface only: names, parameters, types and a docstring that says what each part does.",
        "Every body is `raise NotImplementedError`. No behaviour, no helper that does something, nothing at import time.",
        "The next tasks write the tests and the behaviour against what you declare, so it must cover every clause."),
    types.TEST_WRITER: (
        "Write tests for the clauses. Do not write the behaviour: another task does that after yours has merged.",
        "Every test you add must fail on the code as it is now, with an assertion or an error in its own body. A test that passes today is refused.",
        "So import what does not exist yet inside the test, not at the top, unless the module is already there.",
        "Compare with a literal expected value in the body of the test itself (`assertEqual(result, \"...\")`), at the top level of the body."),
    types.FEATURE: (
        "Make the behaviour of the clauses true. The tests for it are already in the repository and fail now; they must pass.",
        "All other tests must keep passing. You cannot change a test.",
        "Your change is checked with small faults put into the lines you wrote: a line that no test would miss counts against it, so write no more than is needed."),
    types.CHARACTERISATION: (
        "Write tests that pin what the code named by the clauses does today, before another task restructures it.",
        "Every test you add must pass on the code as it is now, and must fail if that code is broken in some way. A test that notices nothing is refused.",
        "Compare with a literal expected value in the body of the test itself (`assertEqual(result, \"...\")`), at the top level of the body."),
    types.REFACTOR: (
        "Restructure the code as the clauses say. What it does must not change in any way.",
        "All tests must keep passing. You cannot change a test."),
    types.DOCS: (
        "Describe the behaviour of the clauses for a user of the project. The code is done; do not change it.",
        "Say only what the clauses and the code say."),
}
LANGUAGE = {
    repos.MARKDOWN: (
        "Python. Tests are `unittest` test cases in `tests/`. Run one file with `PYTHONPATH=/env/python:. python3 -m unittest tests/test_x.py`.",
        "New and changed code is typed (mypy, strict), formatted by ruff, and at most 100 columns wide. Old findings in a file do not count, new ones do. "
        "In a new file every finding counts. Comments that silence a tool are refused."),
    repos.NOTES: (
        "TypeScript, run by Node as it is. Tests use `node:test` and `node:assert/strict` in `tests/`. Run one file with `node --test tests/x.test.ts`.",
        "Code is typed (tsc, strict) and formatted by biome. Comments that silence a tool are refused."),
}


def place(location: str) -> str:
    """A finding's location cut to a path, a line and a test name of a fixed alphabet; "" if anything else is left."""
    found = _PLACE.match(location)
    return found[0] if found else ""


def findings_text(findings: list[Finding]) -> str:
    lines = sorted({f"- {f.gate} {f.code} at {place(f.location) or 'an unnamed place'}" for f in findings})
    more = [f"- and {len(lines) - MAX_FINDINGS} more"] if len(lines) > MAX_FINDINGS else []
    return "\n".join([*lines[:MAX_FINDINGS], *more])


def _bullets(lines: tuple[str, ...] | list[str]) -> str:
    return "\n".join(f"- {line}" for line in lines)


def _clause(clause: dict) -> str:
    examples = "\n".join(f"  - Given: {e['given']}\n    Then: {e['then']}" for e in clause["examples"])
    return f"{clause['id']}. {clause['text']}\n{examples}"


def text(task: specs.Task, rejected: list[Finding] | None = None, cut: str = "") -> str:
    """`rejected`: the findings of the try before, whose change is in the files. `cut`: why Z1 ended it, if it did."""
    spec = specs.load(task.spec)
    clauses = "\n".join(_clause(c) for c in spec.clauses if c["id"] in task.clauses)
    parts = [
        f"You are working on one task in the repository in the current folder.\n\n# {spec.title}\n\n{spec.why}",
        f"## What must be true\n\n{clauses}",
        f"## Not part of this\n\n{_bullets(spec.out_of_scope)}" if spec.out_of_scope else "",
        f"## Your task: {task.type}\n\n{_bullets(RULES[task.type])}",
        "## Limits\n\n" + _bullets([
            f"You may add or change only: {', '.join(f'`{p}`' for p in task.allowed)}. A change anywhere else is refused, "
            "so remove files you made for yourself.",
            "At most 25 files, 400 changed lines, and 30,000 bytes in a file. No new dependency. There is no network.",
            "Leave your work in the files. Do not commit; the factory takes the change from the folder."]),
        "## Checks\n\n" + _bullets([
            *LANGUAGE[task.repository],
            f"`{CHECK} FILE...` runs the linter, the formatter's check and the type checker on files, as the factory will.",
            "`factory-test` runs the whole test suite, as the factory will. It takes no arguments and can be used at most 20 times."]),
        "## If a clause does not say enough\n\n"
        f"Do not guess when two readings of a clause give different behaviour and neither the examples nor the code settle it. Write `{gap.FILE}` in the "
        'top folder and stop: `{"clause": "C1", "question": "one question", "options": ["one answer", "another answer"]}`. '
        "An operator answers it. Do not use it for anything you can find out yourself.",
    ]
    if cut:
        parts.append(f"## An earlier try did not finish\n\nIt was ended because of its {CUTS.get(cut, 'end')}. What it had changed is already in "
                     "the files. It may be wrong as a whole.")
    elif rejected is not None:
        parts.append("## An earlier try was refused\n\nIts change is already in the files. It may be wrong as a whole. These are the gates that "
                     f"refused it, what they found and where:\n\n{findings_text(rejected)}")
    return "\n\n".join(p for p in parts if p) + "\n"
