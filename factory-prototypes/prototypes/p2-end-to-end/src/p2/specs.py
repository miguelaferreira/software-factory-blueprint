"""Specs, the plans made from them by fixed patterns, and the references and held-out examples beside them (0166).

A spec folder holds `spec.json` (what the operator signs and an agent is told), `reference/<step>.patch` and `held-out/`.
Only `spec.json` ever reaches an agent.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from factory import task_types as types
from p18 import canonical
from p2 import repos

SPECS = Path(__file__).resolve().parents[2] / "specs"
SPEC_FILE, REFERENCE, HELD_OUT = "spec.json", "reference", "held-out"
FEATURE, FEATURE_API, FIX, REFACTOR = KINDS = ("feature", "feature-api", "fix", "refactor")
TESTS, SOURCE, DOCS = "tests", "source", "docs"  # the groups of paths a spec names
FIELDS = {"schema", "id", "title", "kind", "size", "repository", "why", "clauses", "out_of_scope", "risk", "ceiling_usd", "after", "paths"}
SCHEMA = "factory.p2-spec/1"
MIN_CLAUSES, MAX_CLAUSES = 2, 3
MIN_HELD_OUT, MAX_HELD_OUT = 5, 10
# kind -> its steps in order: (step, task type, which group of paths it may touch). Each step needs the one before it.
PATTERNS: dict[str, tuple[tuple[str, str, str], ...]] = {
    FEATURE: (("tests", types.TEST_WRITER, TESTS), ("build", types.FEATURE, SOURCE), ("docs", types.DOCS, DOCS)),
    FEATURE_API: (("interface", types.INTERFACE, SOURCE), ("tests", types.TEST_WRITER, TESTS), ("build", types.FEATURE, SOURCE),
                  ("docs", types.DOCS, DOCS)),
    FIX: (("tests", types.TEST_WRITER, TESTS), ("build", types.FEATURE, SOURCE)),
    REFACTOR: (("characterise", types.CHARACTERISATION, TESTS), ("refactor", types.REFACTOR, SOURCE)),
}
# The order specs are handed in, which decides who goes first where paths overlap.
ORDER = ("abbr-first-only", "text-preview", "table-short-rows", "option-words", "attr-list-search",
         "title-tidy", "slug-capitals", "slug-parts")


class SpecInvalid(ValueError):
    """A spec file that breaks the format, or names something that does not exist."""


@dataclass(frozen=True)
class Spec:
    id: str
    title: str
    kind: str
    size: str
    repository: str
    why: str
    clauses: tuple[dict, ...]
    out_of_scope: tuple[str, ...]
    risk: str
    ceiling_usd: float
    after: tuple[str, ...]
    paths: dict[str, tuple[str, ...]]
    sha256: str

    @property
    def folder(self) -> Path:
        return SPECS / self.id

    def held_out(self) -> dict[str, bytes]:
        """Held-out test files by the path they run at. Labels for M9: never shown to an agent, never a gate."""
        return {f"tests/{p.name}": p.read_bytes() for p in sorted((self.folder / HELD_OUT).iterdir())}


@dataclass(frozen=True)
class Task:
    """One task of a plan, as issued: everything but the model and the budget, which the scheduler sets."""

    id: str
    spec: str
    step: str
    type: str
    repository: str
    allowed: tuple[str, ...]
    clauses: tuple[str, ...]
    needs: tuple[str, ...]
    tests_from: str = ""

    def reference(self) -> bytes:
        return (SPECS / self.spec / REFERENCE / f"{self.step}.patch").read_bytes()


def parse(data: bytes) -> Spec:
    raw = json.loads(data)
    if not isinstance(raw, dict) or set(raw) != FIELDS or raw["schema"] != SCHEMA:
        raise SpecInvalid(f"a spec has exactly the fields {sorted(FIELDS)}")
    if raw["kind"] not in KINDS or raw["repository"] not in (repos.MARKDOWN, repos.NOTES):
        raise SpecInvalid(f"{raw['id']}: unknown kind or repository")
    clauses = raw["clauses"]
    if not MIN_CLAUSES <= len(clauses) <= MAX_CLAUSES or [c["id"] for c in clauses] != [f"C{n + 1}" for n in range(len(clauses))]:
        raise SpecInvalid(f"{raw['id']}: {MIN_CLAUSES} to {MAX_CLAUSES} clauses, numbered from C1")
    if any(not c["text"] or not c["examples"] for c in clauses):
        raise SpecInvalid(f"{raw['id']}: every clause has a sentence and an example")
    needed = {group for _step, _type, group in PATTERNS[raw["kind"]]}
    if set(raw["paths"]) != needed or not all(raw["paths"].values()):
        raise SpecInvalid(f"{raw['id']}: a {raw['kind']} spec names paths for {sorted(needed)}")
    return Spec(raw["id"], raw["title"], raw["kind"], raw["size"], raw["repository"], raw["why"], tuple(clauses), tuple(raw["out_of_scope"]),
                raw["risk"], raw["ceiling_usd"], tuple(raw["after"]), {k: tuple(v) for k, v in raw["paths"].items()},
                canonical.sha256(canonical.encode(raw)))


def load(name: str) -> Spec:
    spec = parse((SPECS / name / SPEC_FILE).read_bytes())
    if spec.id != name:
        raise SpecInvalid(f"{name}: the file is for {spec.id}")
    return spec


def load_all() -> list[Spec]:
    return [load(name) for name in ORDER]


def task_id(spec: str, step: str) -> str:
    return f"{spec}-{step}"


def plan(spec: Spec) -> list[Task]:
    """The tasks of a spec, by the pattern of its kind. A spec that comes after another needs that one's last task."""
    needs = tuple(task_id(name, PATTERNS[load(name).kind][-1][0]) for name in spec.after)
    clauses = tuple(c["id"] for c in spec.clauses)
    tasks: list[Task] = []
    for step, task_type, group in PATTERNS[spec.kind]:
        tests_from = tasks[-1].id if task_type == types.FEATURE else ""
        tasks.append(Task(task_id(spec.id, step), spec.id, step, task_type, spec.repository, spec.paths[group], clauses, needs, tests_from))
        needs = (tasks[-1].id,)
    return tasks


def plan_sha256(tasks: list[Task]) -> str:
    return canonical.sha256(canonical.encode({"tasks": [vars(t) | {"allowed": list(t.allowed), "clauses": list(t.clauses), "needs": list(t.needs)}
                                                       for t in tasks]}))


def all_tasks() -> list[Task]:
    return [task for spec in load_all() for task in plan(spec)]


def before(task: Task) -> list[Task]:
    """Every task whose work is in the tree `task` starts from, in merge order."""
    known = {t.id: t for t in all_tasks()}
    found: list[Task] = []
    for name in task.needs:
        found += [t for t in [*before(known[name]), known[name]] if t not in found]
    return found


def prepared(task: Task) -> dict[str, bytes]:
    """The files part A starts a task from: the frozen repository with the references of the tasks before it."""
    return repos.patched(repos.repository(task.repository).files, [t.reference() for t in before(task)])
