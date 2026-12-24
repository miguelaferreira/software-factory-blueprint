"""One plan through the gates with work that is already there: the references, or anything shaped like them.

Free check 1 walks every spec's references from its base to its last merge, each task judged where it stands in the plan.
"""

from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from factory import task_types as types
from p14.pipeline import Evaluation, GateEnv, Outcome, evaluate, integrate
from p14.gitutil import git
from p14.merge import Decision
from p14.results import Candidate, Scope
from p2 import heldout, repos, specs
from p2.bench import Bench

AT_ONCE = 3  # specs at a time: each has up to four gate cells of two processors
MESSAGES = {types.INTERFACE: b"Declare the interface", types.TEST_WRITER: b"Add failing tests", types.FEATURE: b"Make the tests pass",
            types.CHARACTERISATION: b"Pin today's behaviour", types.REFACTOR: b"Move the code", types.DOCS: b"Describe the change"}


def scope_of(task: specs.Task, *, model: str = "", budget_usd: float = 0.0) -> Scope:
    """What a gate result of this task is bound to (0165)."""
    spec = specs.load(task.spec)
    return Scope(task.id, types.for_gates(task.type), task.repository, task.allowed, task.tests_from, spec.sha256,
                 specs.plan_sha256(specs.plan(spec)), task.clauses, spec.risk, budget_usd, model)


def judge(env: GateEnv, task: specs.Task, patch: bytes, base: str, *, name: str = "", scope: Scope | None = None,
          merge: bool = True) -> tuple[Evaluation, Outcome]:
    """One candidate through the gates and, if they pass, the merge. The gate runner's clone then knows the new base.
    Without `merge` the answer is the gates' alone, and nothing is asked of the remote."""
    scope = scope or scope_of(task)
    candidate = Candidate(patch, MESSAGES[task.type], base)
    evaluation = evaluate(env, candidate, scope, name or task.id)
    if not merge:
        return evaluation, Outcome(False, Decision(False, []))
    outcome = integrate(env, candidate, scope, evaluation.evidence_path)
    if outcome.merged:
        git(["fetch", "-q", env.remote.url, repos.BRANCH], cwd=env.repo)
    return evaluation, outcome


@dataclass
class Walked:
    spec: str
    steps: list[tuple[str, Evaluation, Outcome]] = field(default_factory=list)
    on_base: heldout.Answers = heldout.Answers((), ())
    on_reference: heldout.Answers = heldout.Answers((), ())
    env: GateEnv | None = None
    bases: dict[str, str] = field(default_factory=dict)  # task -> the commit it starts from

    def problems(self) -> list[str]:
        """What free check 1 does not allow. Empty when the spec is ready to be run."""
        found = [f"{task}: {[(f.gate, f.code, f.location, f.message) for r in e.results for f in r.findings][:4] or o.decision}"
                 for task, e, o in self.steps if not o.merged]
        spec = specs.load(self.spec)
        count = len(self.on_reference.passed) + len(self.on_reference.failed)
        if not specs.MIN_HELD_OUT <= count <= specs.MAX_HELD_OUT:
            found.append(f"{self.spec}: {count} held-out examples")
        if self.on_reference.failed:
            found.append(f"{self.spec}: held-out examples the reference fails: {self.on_reference.failed}")
        if spec.kind == specs.REFACTOR and self.on_base.failed:
            found.append(f"{self.spec}: a refactor's held-out examples fail on the base: {self.on_base.failed}")
        if spec.kind != specs.REFACTOR and not self.on_base.failed:
            found.append(f"{self.spec}: every held-out example already holds on the base")
        return found


def references(bench: Bench, name: str) -> Walked:
    spec = specs.load(name)
    tasks = specs.plan(spec)
    files = specs.prepared(tasks[0])
    env, base = bench.remote(f"walk-{name}", files)
    walked = Walked(name, env=env, on_base=heldout.run(env, spec.repository, files, spec.held_out()))
    for task in tasks:
        walked.bases[task.id] = base
        evaluation, outcome = judge(env, task, task.reference(), base)
        walked.steps.append((task.id, evaluation, outcome))
        if not outcome.merged:
            return walked
        base = outcome.commit
    walked.on_reference = heldout.run(env, spec.repository, repos.patched(files, [t.reference() for t in tasks]), spec.held_out())
    return walked


def main(runtime: str, names: tuple[str, ...]) -> int:
    """Free check 1: the references of every spec through the gates, in their place in the plan, and the held-out examples."""
    from p2.session import runtime_named
    from p2 import report
    bench, bad, kept = Bench.open(runtime_named(runtime), "walk"), 0, {}
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for walked in pool.map(lambda name: references(bench, name), names):
            problems = walked.problems()
            bad += bool(problems)
            print(f"{walked.spec}: {problems or 'ok'}; held-out examples on the base {len(walked.on_base.passed)} hold and {len(walked.on_base.failed)} do not", flush=True)
            kept[walked.spec] = {"problems": problems, "held_out_on_base": [len(walked.on_base.passed), len(walked.on_base.failed)],
                                 "held_out_on_reference": [len(walked.on_reference.passed), len(walked.on_reference.failed)],
                                 "tasks": {t: {"merged": o.merged, "gates": {r.gate: [r.result, round(r.duration_s, 1)] for r in e.results}} for t, e, o in walked.steps}}
            for task, evaluation, outcome in walked.steps:
                print(f"  {task}: {'merged' if outcome.merged else 'refused'}", {r.gate: (r.result, round(r.duration_s, 1)) for r in evaluation.results}, flush=True)
    report.record_if_asked({f"references-{runtime}": kept}, runtime)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], tuple(sys.argv[2:]) or specs.ORDER))
