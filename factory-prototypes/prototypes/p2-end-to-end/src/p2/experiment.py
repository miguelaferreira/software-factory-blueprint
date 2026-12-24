"""OPERATOR STEPS: the pilot and the run (0160, 0171). `python -m p2.experiment pilot|run --key <handle> [--dry-run]`.

This process holds the provider key, starts P2's own gateway session, and runs cells and gates unattended. Every try leaves its
row on disk as it ends, so a run that stopped goes on where it was: tries that are done are not paid for twice, and part B's
merges are made again from their patches, through the gates, at no cost.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from statistics import mean
from typing import Callable

from adapters.agent.claude_code.adapter import ClaudeCodeAgent
from adapters.presence.secure_enclave import adapter as enclave
from factory import events as ev, gateway, host_firewall, task_types as types
from factory.gateway import Upstream
from p14.results import Finding
from p2 import approve, brief, repos, router as routing, runs, specs, stats, walk, workers as w
from p2.router import T2, T3
from p2.session import CAP_USD, KEY_ENV, PILOT_CAP_USD, Session, key_present, ports_taken, provider, runtime_named, RUNTIMES
from p20.clock import RealClock

PILOT, RUN = "p2-pilot", "p2-run"  # labels of the sessions whose ledgers add up to what was paid
PART_A, PART_PAIRS, PART_B, PART_B_OTHER = "A", "pairs", "B", "B-other-runtime"
PILOT_TASKS = ("text-preview-build", "table-short-rows-tests", "attr-list-search-refactor", "title-tidy-build")  # three larger, one small
ONLY_T2 = frozenset({types.DOCS, types.INTERFACE})  # not run on T3 in part A
CUT_FROM_T3 = frozenset({types.TEST_WRITER, types.CHARACTERISATION})
REPEATS, PAIRS, FEWEST_PAIRS = 3, 8, 4
CUTS = {0: "nothing", 1: "retry comparison to 4 pairs", 2: "and T3 on test-writer and characterisation tasks", 3: "and T3 to 2 runs"}
LEAST_FAILED = 0.35  # the brief's 27 tries for 20 tasks: four pilot tries cannot show that fewer fail
ORDER_SEED = 2
TO_DO = (w.NOT_STARTED, w.INTERRUPTED)  # no answer to anything: run again when the run is started again
PRICES = Path(gateway.__file__).with_name("prices.json")
JUDGES_AGAIN = frozenset({"gate_set"})
OF_THE_RUNTIME = frozenset({"runtime", "cell_image"})  # one spec of part B runs on the other runtime on purpose
FORECAST_FILE, PILOT_FILE = repos.STATE / "forecast.json", repos.STATE / "pilot.json"


class Refused(RuntimeError):
    """Nothing was started, and why."""


# -- what was paid and done -------------------------------------------------------------------------------------------------

def spent(labels: tuple[str, ...] = (PILOT, RUN), folder: Path = repos.STATE / "ledgers") -> float:
    """What P2's paid sessions have cost, from their ledgers. The cap holds over all of them together."""
    total = 0.0
    for path in sorted(folder.glob("*.jsonl")) if folder.is_dir() else []:
        if any(f"-{label}-" in path.name for label in labels):
            lines = path.read_text().splitlines()
            for n, line in enumerate(lines, 1):
                try:
                    entry = json.loads(line)
                except ValueError:
                    if n < len(lines):
                        raise
                    continue  # the last line of a session that was killed while it wrote
                if entry["kind"] == ev.KIND_MODEL_CALL:
                    total += entry["data"]["cost_usd"]
    return total


def rows(label: str, root: Path = w.RUNS) -> list[dict]:
    """Every try of the sessions with this label, in the order they started."""
    return sorted((json.loads(p.read_text()) for p in root.glob(f"{label}-*/tries/*/{w.ROW}")), key=lambda r: r["started"])


def patch_of(row: dict, root: Path = w.RUNS) -> bytes:
    return (root / row["run"] / "tries" / row["try"] / w.PATCH).read_bytes()


def findings_of(row: dict) -> tuple[Finding, ...]:
    return tuple(Finding(f["gate"], f["code"], f["location"], f["message"]) for f in row["findings"])


# -- the plan --------------------------------------------------------------------------------------------------------------

def singles(cut: int = 0) -> list[tuple[specs.Task, str, int]]:
    """Part A: task, tier, run."""
    out = []
    for task in specs.all_tasks():
        out += [(task, T2, n) for n in range(1, REPEATS + 1)]
        if task.type not in ONLY_T2 and not (cut >= 2 and task.type in CUT_FROM_T3):
            out += [(task, T3, n) for n in range(1, REPEATS + (0 if cut >= 3 else 1))]
    random.Random(ORDER_SEED).shuffle(out)
    return out


def ident(task: specs.Task, tier: str, n: int, kind: str = "") -> str:
    return f"{task.id}-{kind}{tier.lower()}-{n}"


def chosen_for_pairs(done: list[dict], cut: int = 0) -> list[dict]:
    """Rejected T2 tries that left a patch, one per task before a second of any, in a drawn order."""
    draw = random.Random(ORDER_SEED)
    groups = [sorted(g, key=lambda r: r["repeat"]) for _, g in
              sorted(stats.by((r for r in done if r["part"] == PART_A and r["tier"] == T2 and r["outcome"] == w.REJECTED and r["patch_bytes"]), "task").items())]
    draw.shuffle(groups)
    order = [g[i] for i in range(REPEATS) for g in groups if i < len(g)]
    return order[:FEWEST_PAIRS if cut >= 1 else PAIRS]


def projection(pilot: list[dict], cut: int = 0) -> dict:
    """The whole plan at the pilot's prices: the mean of a try per repository and tier. A retry is priced as a try."""
    price = {key: mean(r["spent_usd"] for r in group) for key, group in stats.by(pilot, "repository", "tier").items()}
    first = [r for r in pilot if r["tier"] == T2]
    failed = max(LEAST_FAILED, 1 - stats.rate(first))
    parts = {"pilot": sum(r["spent_usd"] for r in pilot), "part_a": sum(price[t.repository, tier] for t, tier, _ in singles(cut)),
             "pairs": (FEWEST_PAIRS if cut >= 1 else PAIRS) * (price[repos.MARKDOWN, T2] + price[repos.MARKDOWN, T3]),
             "part_b": sum(price[t.repository, T2] + failed * price[t.repository, T3] for t in specs.all_tasks())}
    return {"cut": cut, "cuts": CUTS[cut], "usd": round(sum(parts.values()), 2), "parts": {k: round(v, 2) for k, v in parts.items()},
            "usd_per_try": {"/".join(k): round(v, 4) for k, v in price.items()}, "failed_share_assumed": round(failed, 2)}


def frozen(session: Session) -> dict:
    """What may not change between the pilot and the end of the run (0160 point 2)."""
    hidden = hashlib.sha256(b"".join(t.reference() for t in specs.all_tasks()) + b"".join(d for s in specs.load_all() for _, d in sorted(s.held_out().items())))
    texts = "".join(brief.text(t) for t in specs.all_tasks())
    return {"specs": {s.id: s.sha256 for s in specs.load_all()}, "plans": specs.plan_sha256(specs.all_tasks()), "briefs": hashlib.sha256(texts.encode()).hexdigest(),
            "models": routing.MODELS, "small_model": routing.SMALL_MODEL, "effort": routing.EFFORT, "max_output_tokens": routing.MAX_OUTPUT_TOKENS,
            "budgets_usd": routing.BUDGET_USD, "most_tries": routing.MOST_TRIES,
            "max_turns": w.MAX_TURNS, "cell_timeout_s": w.CELL_TIMEOUT_S, "agent": ClaudeCodeAgent.name, "agent_version": ClaudeCodeAgent().version(),
            "gate_set": session.bench.store.gate_set_version(), "prices": hashlib.sha256(PRICES.read_bytes()).hexdigest(), "references_and_held_out": hidden.hexdigest(),
            "repositories": {name: repos.repository(name).sha256 for name in (repos.MARKDOWN, repos.NOTES)}, "cell_image": session.cell_image,
            "runtime": session.bench.runtime.name}


# -- one paid session ----------------------------------------------------------------------------------------------------

@dataclass
class Experiment:
    """The parts of the plan on an open session. The tests give it a scripted agent and a provider that is a fake."""

    session: Session
    label: str
    agent: Callable = w.real_agent
    secret_values: tuple[str, ...] = ()
    root: Path = w.RUNS
    recordings: Path = field(default_factory=lambda: w.recorder.RECORDINGS)
    say: Callable[[str], None] = print
    slots: int = 0  # 0: as many as the plan and the runtime allow

    def crew(self, part: str, jobs: dict[str, w.Job], router) -> w.AgentWorkers:
        return w.AgentWorkers(self.session, RealClock(), jobs, router, f"{self.label}-{time.strftime('%Y%m%dT%H%M%S')}-{part.lower()}", self.agent,
                              secret_values=self.secret_values, recordings=self.recordings, runs=self.root)

    def drive(self, part: str, jobs: dict[str, w.Job], router, tasks: list) -> bool:
        """Whether nothing stopped it: False when the cap was reached, or nothing starts any more."""
        if not tasks:
            return True
        crew = self.crew(part, jobs, router)
        self.say(f"part {part}: {len(tasks)} tasks, run {crew.name}")
        runs.drive(self.session, crew, tasks, slots=self.slots, say=self.say)
        if crew.exhausted or crew.away:
            self.say(f"part {part} stopped: " + ("the cap refused a call" if crew.exhausted else f"nothing starts: {crew.rows[-1]['reason']}"))
        return not crew.exhausted and not crew.away

    def one_try_each(self, part: str, wanted: list[tuple[str, w.Job, str]]) -> bool:
        """Single tries: name, job, tier. Those with a row already are done."""
        done = {r["job"] for r in rows(self.label, self.root) if r["outcome"] not in TO_DO}
        left = [(name, job, tier) for name, job, tier in wanted if name not in done]
        # Each try is a repository of its own to the scheduler: tries of one task never touch each other's files.
        whole = self.drive(part, {n: j for n, j, _ in left}, routing.OneTry({n: tier for n, _, tier in left}),
                           [runs.scheduled(name, job.task, repository=name) for name, job, _ in left])
        missing = {name for name, _, _ in wanted} - {r["job"] for r in rows(self.label, self.root) if r["outcome"] not in TO_DO}
        if missing:
            self.say(f"part {part}: {len(missing)} tries did not run to an end; start the run again to do them")
        return whole and not missing

    def part_a(self, made: runs.Prepared, wanted: list[tuple[specs.Task, str, int]], part: str = PART_A) -> bool:
        return self.one_try_each(part, [(ident(t, tier, n), w.Job(t, made.envs[t.spec], made.bases[t.id], part=part, run=n), tier) for t, tier, n in wanted])

    def pairs(self, made: runs.Prepared, cut: int = 0) -> bool:
        wanted, known = [], {t.id: t for t in specs.all_tasks()}
        for row in chosen_for_pairs(rows(self.label, self.root), cut):
            task = known[row["task"]]
            job = w.Job(task, made.envs[task.spec], made.bases[task.id], part=PART_PAIRS, run=row["repeat"], patch=patch_of(row, self.root), findings=findings_of(row))
            wanted += [(ident(task, tier, row["repeat"], "retry-"), job, tier) for tier in (T2, T3)]
        return self.one_try_each(PART_PAIRS, wanted)

    def part_b(self, names: tuple[str, ...] = specs.ORDER, part: str = PART_B) -> bool:
        """Every spec from its first task to its last merge. What an earlier session merged is merged again from its patch."""
        plan = runs.plan_of(self.session.bench, names, f"{self.label}-{part.lower()}")
        router, jobs = routing.Escalation(), {k: replace(j, part=part) for k, j in plan.jobs.items()}
        merged, parked = set(), set()
        for row in rows(self.label, self.root):
            if row["part"] != part or row["task"] not in jobs or row["outcome"] in (*TO_DO, w.NOT_JUDGED):
                continue
            job = jobs[row["task"]]
            if row["outcome"] == w.MERGED:
                _, outcome = walk.judge(job.env, job.task, patch_of(row, self.root), job.env.remote.tip(repos.BRANCH), name=f"again-{row['try']}",
                                        scope=walk.scope_of(job.task, model=row["model"], budget_usd=row["budget_usd"]))
                if not outcome.merged:
                    raise Refused(f"{row['try']} was merged before and is refused now: {outcome.decision.findings}")
                merged.add(row["task"])
            elif row["outcome"] in (w.REJECTED, w.CUT):
                signature = (row["reason"],) if row["outcome"] == w.CUT else routing.signature(list(findings_of(row)))
                if not router.again(row["task"], signature):
                    parked.add(row["task"])
                if row["patch_bytes"]:
                    jobs[row["task"]] = replace(job, patch=patch_of(row, self.root), findings=findings_of(row))
            else:  # a gap or a containment event: it waits for the operator
                parked.add(row["task"])
        blocked = set(parked)
        for task in plan.tasks:  # in plan order, so what needs a blocked task is found in one pass
            if blocked.intersection(task.needs):
                blocked.add(task.id)
        tasks = [replace(t, needs=tuple(n for n in t.needs if n not in merged)) for t in plan.tasks if t.id not in merged | blocked]
        whole = self.drive(part, jobs, router, tasks)
        # A task whose last try never ran to an end is still to do; one that merged or was parked is not.
        last = {r["task"]: r["outcome"] for r in rows(self.label, self.root) if r["part"] == part}
        return whole and not {*TO_DO, w.NOT_JUDGED}.intersection(last.values())


def store_forecast(done: list[dict], path: Path = FORECAST_FILE) -> dict:
    """Part B's price per spec, from part A alone and written before part B's first call. Never written twice."""
    if path.is_file():
        return json.loads(path.read_text())
    judged = [r for r in done if r["outcome"] not in (*TO_DO, w.NOT_JUDGED)]
    singles_ = [r for r in judged if r["part"] == PART_A]
    retries = [r["spent_usd"] for r in judged if r["part"] == PART_PAIRS and r["tier"] == T3]
    found = {"at": time.time(), "usd": stats.forecast(plan_rows(), singles_, mean(retries) if retries else None, T2),
             "from": {"singles": len(singles_), "retries": len(retries)}}
    path.write_text(json.dumps(found, indent=1))
    return found


def plan_rows() -> list[dict]:
    return [{"task": t.id, "spec": t.spec, "type": t.type, "repository": t.repository} for t in specs.all_tasks()]


def pilot_checks(done: list[dict], index: list[dict]) -> dict:
    """What the pilot has to show before the full run may start."""
    calls = [(r["model"], c) for r in done for c in r["calls"] if c["model"] != routing.SMALL_MODEL]
    return {"tries": len(done), "every_try_ran": len(done) == 2 * len(PILOT_TASKS) and all(r["outcome"] not in (*TO_DO, w.NOT_JUDGED) for r in done),
            "effort_arrives": bool(calls) and all(c["effort"] == routing.EFFORT for _, c in calls), "model_as_asked": all(c["model"] == model for model, c in calls),
            "recorded_whole": bool(index) and all(i["whole"] for i in index), "no_credential_found": all(i["credentials_removed"] == 0 for i in index),
            "priced": all(c["usd"] > 0 for _, c in calls if not c["rejected"])}


# -- the operator's two commands --------------------------------------------------------------------------------------------

def ready(key: Path | None, dry: bool, runtime) -> tuple[list[str], list[dict]]:
    """Everything that must be true before a paid call; what is not, in words."""
    problems, approvals = [], []
    if key is None:
        problems.append("KEY=<handle of your presence key> is needed: the approvals are checked against it")
    else:
        try:
            approvals = approve.verify_all(enclave.public_line(key))
        except (approve.NotApproved, OSError) as exc:
            problems.append(f"not every spec is approved: {exc}. Run make p2-approve")
    if runtime.has_host_bridge():
        status = host_firewall.marker_status(host_firewall.load())
        if status.state != host_firewall.STATE_INSTALLED:
            problems.append(f"host firewall {status.state}: {status.detail} (sudo host/cell-firewall.sh install)")
    taken = [] if dry else ports_taken()
    if taken:
        problems.append(f"ports {taken} are in use: another prototype's cells are running")
    if not dry and not key_present():
        problems.append(f"{KEY_ENV} is not set in this shell; export it here and only here")
    return problems, approvals


def paid(runtime, label: str, cap: float, already: float, upstream: Upstream | None = None) -> Session:
    session = Session.open(runtime, label, upstream or provider(), cap)
    session.plane.budget.spent_usd = already  # the cap is on the running total over sessions
    return session


def index_of(label: str, root: Path = w.RUNS) -> list[dict]:
    return [entry for path in sorted(root.glob(f"{label}-*/recordings-index.json")) for entry in json.loads(path.read_text())]


def changes(now: dict, kept: dict) -> list[str]:
    """What differs from the frozen conditions, as they read after a round through JSON."""
    now = json.loads(json.dumps(now))
    return [k for k in sorted(now.keys() | kept.keys()) if now.get(k) != kept.get(k)]


def changed_since_pilot(now: dict, kept: dict) -> list[str]:
    """What changed since the pilot's paid tries. Refused, unless it is the gates alone: they came after the money, and
    can judge the same patches again (0173). Without a pilot nothing has changed."""
    changed = changes(now, kept["frozen"]) if kept else []
    if set(changed) - JUDGES_AGAIN:
        raise Refused(f"changed since the pilot's tries: {changed}. They were paid for under other conditions; set .factory/p2/{PILOT_FILE.name} and its runs aside to pay again")
    return changed


def judged_again(made: runs.Prepared, done: list[dict], root: Path = w.RUNS) -> list[dict]:
    """The patches of `done` through the gates as they are now. No model, no merge, and the tries' own rows stay as they are."""
    known = {t.id: t for t in specs.all_tasks()}

    def one_spec(tries: list[dict]) -> list[dict]:
        found = []
        for row in tries:
            task = known[row["task"]]
            evaluation, _ = walk.judge(made.envs[task.spec], task, patch_of(row, root), made.bases[task.id], name=f"again-{row['try']}", merge=False,
                                       scope=walk.scope_of(task, model=row["model"], budget_usd=row["budget_usd"]))
            found.append({"try": row["try"], "before": row["outcome"], "now": w.ACCEPTED if evaluation.passed else w.REJECTED,
                          "gates": [w.gate_row(r) for r in evaluation.results]})
        return found
    groups = stats.by([r | {"spec": known[r["task"]].spec} for r in done if r["outcome"] in (w.ACCEPTED, w.REJECTED)], "spec")
    with ThreadPoolExecutor(walk.AT_ONCE) as pool:  # one at a time per spec: they share a clone
        return [entry for found in pool.map(one_spec, groups.values()) for entry in found]


def pilot(runtime, secrets: tuple[str, ...]) -> int:
    names = tuple(dict.fromkeys(t.spec for t in specs.all_tasks() if t.id in PILOT_TASKS))
    kept = json.loads(PILOT_FILE.read_text()) if PILOT_FILE.is_file() else {}
    again = kept.get("judged_again", [])
    session = paid(runtime, PILOT, PILOT_CAP_USD, spent((PILOT,)))
    try:
        unchanged = frozen(session)
        changed = changed_since_pilot(unchanged, kept)
        print("walking the references of four specs, about five minutes, nothing paid ...", flush=True)
        made = runs.prepare(session.bench, names)
        whole = Experiment(session, PILOT, secret_values=secrets, slots=1).part_a(made, [(t, tier, 1) for t in specs.all_tasks() if t.id in PILOT_TASKS for tier in (T2, T3)], "pilot")
        if changed:
            print("the gates changed since: judging the pilot's patches again, nothing paid ...", flush=True)
            again.append({"at": time.time(), "gate_set_before": kept["frozen"]["gate_set"], "gate_set": unchanged["gate_set"], "tries": judged_again(made, rows(PILOT))})
            for entry in again[-1]["tries"]:
                print(f"  {entry['try']}: {entry['before']} -> {entry['now']}")
    finally:
        session.close()
    done = [r for r in rows(PILOT) if r["outcome"] not in TO_DO]
    checks = pilot_checks(done, index_of(PILOT)) | {"ran_to_its_end": whole}
    enough = {(r["repository"], r["tier"]) for r in done} >= {(r, t) for r in (repos.MARKDOWN, repos.NOTES) for t in (T2, T3)}
    projections = [projection(done, cut) for cut in CUTS] if enough else []
    PILOT_FILE.write_text(json.dumps({"at": time.time(), "complete": whole, "checks": checks, "projections": projections, "spent_usd": spent((PILOT,)),
                                      "frozen": unchanged, "judged_again": again}, indent=1))
    print(json.dumps({"checks": checks, "projections": projections}, indent=1))
    return verdict(projections, checks)


def verdict(projections: list[dict], checks: dict) -> int:
    failed = [k for k, ok in checks.items() if ok is False]
    if failed or not projections:
        print(f"STOP: the pilot does not show {failed or 'a price for every model and repository'}. Do not start the run.")
        return 1
    fits = next((p for p in projections if p["usd"] <= CAP_USD), None)
    if projections[0]["usd"] <= CAP_USD:
        print(f"The full plan is projected at ${projections[0]['usd']} of ${CAP_USD}. Next: make p2-run")
        return 0
    print(f"STOP: the full plan is projected at ${projections[0]['usd']}, over the cap of ${CAP_USD}. " +
          (f"With CUT={fits['cut']} ({', '.join(CUTS[c] for c in range(1, fits['cut'] + 1))}) it would be ${fits['usd']}: your decision."
           if fits else f"Even with every cut the brief allows it is ${projections[-1]['usd']}."))
    return 1


def full(runtime, secrets: tuple[str, ...], cut: int, other_runtime_spec: str) -> int:
    kept = json.loads(PILOT_FILE.read_text()) if PILOT_FILE.is_file() else {}
    if not kept.get("projections") or not all(v for v in kept["checks"].values()):
        raise Refused("the pilot has not run to its end: make p2-pilot first")
    if kept["projections"][cut]["usd"] > CAP_USD:
        raise Refused(f"projected ${kept['projections'][cut]['usd']} with CUT={cut} is over the cap of ${CAP_USD}")
    session = paid(runtime, RUN, CAP_USD, spent())
    try:
        changed = [k for k in changes(frozen(session), kept["frozen"]) if not (other_runtime_spec and k in OF_THE_RUNTIME)]
        if changed:
            raise Refused(f"changed since the pilot: {changed}")
        work = Experiment(session, RUN, secret_values=secrets)
        if other_runtime_spec:
            return 0 if work.part_b((other_runtime_spec,), PART_B_OTHER) else 1
        print("walking the references of all specs, about ten minutes, nothing paid ...", flush=True)
        made = runs.prepare(session.bench, specs.ORDER)
        whole = work.part_a(made, singles(cut)) and work.pairs(made, cut)
        if whole:
            print("forecast for part B:", json.dumps(store_forecast(rows(RUN))["usd"]))
            whole = work.part_b()
    finally:
        session.close()
    print(f"spent in all: ${spent():.2f}. " + ("Next: make p2-judge" if whole else "The run stopped early; what is done is kept. Start it again to go on, or make p2-report."))
    return 0 if whole else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="p2-experiment")
    parser.add_argument("what", choices=("pilot", "run"))
    parser.add_argument("--key", type=Path)
    parser.add_argument("--runtime", default="apple-container", choices=sorted(RUNTIMES))
    parser.add_argument("--cut", type=int, choices=sorted(CUTS), default=0)
    parser.add_argument("--only-spec", default="", choices=("", *specs.ORDER), help="part B for one spec, to show the other runtime works")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    runtime = RUNTIMES[args.runtime]() if args.dry_run else runtime_named(args.runtime)
    problems, approvals = ready(args.key, args.dry_run, runtime)
    print(f"P2 {args.what} on {args.runtime}: {len(approvals)} specs approved; paid so far ${spent():.2f} of ${CAP_USD}. Models {routing.MODELS}, effort {routing.EFFORT}. "
          "Check their prices against shared/factory/prices.json on the day.")
    if args.dry_run:
        plan = [(t, tier, 1) for t in specs.all_tasks() if t.id in PILOT_TASKS for tier in (T2, T3)] if args.what == "pilot" else singles(args.cut)
        for task, tier, n in plan:
            print(f"  {ident(task, tier, n)}")
        print(f"{len(plan)} single tries" + ("" if args.what == "pilot" else f", up to {FEWEST_PAIRS if args.cut else PAIRS} pairs of retries, then {len(specs.ORDER)} specs end to end"))
        print("before a real run: " + ("; ".join(problems) or "nothing is missing") + "\ndry run: nothing was started and nothing was paid.")
        return 0
    if problems:
        print("refused:\n- " + "\n- ".join(problems))
        return 2
    secrets = (os.environ[KEY_ENV],)
    try:
        return pilot(runtime, secrets) if args.what == "pilot" else full(runtime, secrets, args.cut, args.only_spec)
    except Refused as exc:
        print(f"refused: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
