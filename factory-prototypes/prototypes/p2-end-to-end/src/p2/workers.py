"""Real workers behind the scheduler's interface (0167): an agent in a cell, then the gates, then the merge.

A task the scheduler knows is a `Job` here: which plan task, from which base, on which remote, and whether it merges.
Every try, whatever became of it, leaves one row: what it cost, how long each part took, and why it ended.
"""

from __future__ import annotations

import io
import json
import secrets
import tarfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable

from adapters.agent.claude_code.adapter import ClaudeCodeAgent
from adapters.agent.interface import AgentHarness, AgentTask
from factory import events as ev, task_types as types
from factory.gateway import SCOPE_CELL, Budget, CellTerms
from factory.monitor import DEFAULT_THRESHOLD
from factory.orchestrator import KILL_REASON_MONITOR, KILL_REASON_TIMEOUT, KILL_REASON_BRIDGE, RunResult
from p14.gitutil import git
from p14.pipeline import GateEnv
from p14.results import Finding
from p2 import brief, gap, heldout, patches, recorder, repos, router as routing, specs, walk
from p2.session import Session
from p20.workers import FOREVER, SPEC_GAP, TRY_CUT, CellEnd, GateEnd, Task

RUNS = repos.STATE / "runs-p2"
MAX_TURNS, CELL_TIMEOUT_S = 120, 2400  # wide: M6 and M7 are to see where tries end by themselves
START_SPACING_S = 3.0  # two cells started in the same instant can be given the same subnet (P20)
GATE_RUNS = 2
GATE_WAIT_S = 1800
SETTLE_S = 600  # how long a row waits for an answer that is still coming in: the provider's own limit
AWAY_AFTER = 4  # tries in a row that did not start
PATCH, ROW = "patch.diff", "row.json"
WITH_HELD_OUT = frozenset({types.FEATURE, types.REFACTOR})  # types whose accepted work the held-out examples can judge
AGENT_ERROR, NOTHING_CHANGED = "cut:agent-error", "cut:nothing-changed"
# What tools leave behind in a work folder. It is not work, so it is left out of the patch; everything else is in it.
LEFTOVERS = frozenset({"__pycache__", ".mypy_cache", ".ruff_cache", ".pytest_cache", ".git", "node_modules"})
MERGED, REJECTED, ACCEPTED, CUT, GAP, NOT_STARTED, CONTAINED, NOT_JUDGED, INTERRUPTED = OUTCOMES = (
    "merged", "rejected", "accepted", "cut", "gap", "not-started", "contained", "not-judged", "interrupted")  # `accepted`: passed, and not meant to merge


@dataclass(frozen=True)
class Job:
    task: specs.Task
    env: GateEnv
    base: str = ""  # a commit; "": the remote's tip when the cell starts
    merge: bool = False
    part: str = "A"
    run: int = 1
    patch: bytes = b""  # a rejected change to go on from
    findings: tuple[Finding, ...] = ()  # and what refused it


@dataclass
class _Try:
    task: Task
    job: Job
    name: str
    tier: str
    n: int
    base: str
    budget: Budget
    record: recorder.TryRecorder | None
    started: float
    row: dict = field(default_factory=dict)
    stop: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None
    result: RunResult | None = None
    error: str = ""
    patch: bytes = b""
    findings: tuple[Finding, ...] = ()
    cut: str = ""
    passed: bool = False
    elapsed_s: float = 0.0


def tree(repo: Path, commit: str) -> dict[str, bytes]:
    """The files of a commit, from the gate runner's own clone."""
    data = git(["archive", "--format=tar", commit], env={"GIT_DIR": str(repo)}).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        return {m.name: tar.extractfile(m).read() for m in tar if m.isfile()}  # type: ignore[union-attr]


def workspace_patch(base: dict[str, bytes], clean: Path, moved: tuple[str, ...] = ()) -> bytes:
    """What the cell changed: the clean copy against the base. `moved` are files the factory itself took out."""
    found = {p.relative_to(clean).as_posix(): p.read_bytes() for p in sorted(clean.rglob("*"))
             if p.is_file() and not p.is_symlink() and not LEFTOVERS.intersection(p.relative_to(clean).parts)}
    found.pop(gap.FILE, None)
    kept = {name: base[name] for name in moved if name in base and name not in found}
    leftover = {n: d for n, d in base.items() if LEFTOVERS.intersection(PurePosixPath(n).parts)}
    new = leftover | kept | found
    return patches.between(base, new) if new != base else b""


def real_agent(tier: str, _job: Job, _n: int) -> AgentHarness:
    return ClaudeCodeAgent(routing.MODELS[tier], routing.EFFORT, routing.MAX_OUTPUT_TOKENS)


@dataclass
class AgentWorkers:
    session: Session
    clock: object
    jobs: dict[str, Job]
    router: object  # router.Escalation or router.OneTry
    name: str  # the run: its rows and patches are kept below it
    agent: Callable[[str, Job, int], AgentHarness] = real_agent
    budgets: dict[str, float] = field(default_factory=lambda: dict(routing.BUDGET_USD))
    record: bool = True
    timeout_s: int = CELL_TIMEOUT_S
    max_turns: int = MAX_TURNS
    threshold: int | None = DEFAULT_THRESHOLD
    secret_values: tuple[str, ...] = ()
    recordings: Path = recorder.RECORDINGS
    runs: Path = RUNS
    rows: list[dict] = field(default_factory=list)
    gaps: list[dict] = field(default_factory=list)
    index: list[dict] = field(default_factory=list)
    exhausted: bool = False  # the session's cap refused a call: nothing more may start
    away: bool = False  # one try after another did not start: the provider or the runtime is away, so nothing more may start

    def __post_init__(self) -> None:
        self._cells: dict[str, _Try] = {}
        self._gates: dict[str, _Try] = {}
        self._last: dict[str, _Try] = {}  # task -> its last try that was rejected: what the next one goes on from
        self._ended: dict[str, _Try] = {}  # task -> the try whose cell ended and whose gates have not started
        self._start, self._started_at = threading.Lock(), 0.0
        self._merge: dict[int, threading.Lock] = {}
        self._serial = not self.session.plane.runtime.has_host_bridge()  # behind a relay cells cannot be told apart
        self.folder.mkdir(parents=True, exist_ok=True)

    @property
    def folder(self) -> Path:
        return self.runs / self.name

    # -- the cell --------------------------------------------------------------------------------------------------------

    def start_cell(self, task: Task) -> str:
        job, tier = self.jobs[task.id], self.router.tier(task.id)
        n = self.router.tries(task.id) + 1
        name = f"{task.id}-{n}-{tier.lower()}-{secrets.token_hex(3)}"
        repository = job.task.repository
        found = _Try(task, job, name, tier, n, job.base or job.env.remote.tip(repos.BRANCH), Budget(self.budgets[tier]),
                     recorder.TryRecorder(name, repository, self.secret_values, self.recordings) if self.record else None, self.clock.now())
        found.thread = threading.Thread(target=self._cell, args=(found,), name=name, daemon=True)
        self._cells[name] = found
        found.thread.start()
        return name

    def _cell(self, t: _Try) -> None:
        with self._start:
            wait = self._started_at + START_SPACING_S - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._started_at = time.monotonic()
        try:
            self._run(t)
        except Exception as exc:  # noqa: BLE001 - nothing ran (CellStartRefused), or Z1 failed: not the task's failure
            t.error = f"{type(exc).__name__}: {exc}"[:300]

    def _run(self, t: _Try) -> None:
        if self.exhausted or self.away:
            t.error = "the run is over"
            return
        job, last = t.job, self._last.get(t.task.id)
        rejected = last.patch if last else job.patch
        findings = last.findings if last else job.findings
        files = tree(job.env.repo, t.base)
        start = repos.patched(files, [rejected]) if rejected else files
        agent = self.agent(t.tier, job, t.n)
        text = brief.text(job.task, list(findings) if rejected else None, last.cut if last else "")
        repository = job.task.repository
        if t.record:
            spec = specs.load(job.task.spec)
            t.record.issue(task=job.task.id, spec=job.task.spec, spec_sha256=spec.sha256, clauses=list(job.task.clauses), type=job.task.type,
                           allowed=list(job.task.allowed), role="builder", repository=repository, taint=[], text=text, tier=t.tier, model=agent.model() or "",
                           effort=routing.EFFORT, n=t.n, base=t.base, agent=agent.name, agent_version=agent.version(), budget_usd=t.budget.cap_usd)
        models = frozenset({routing.MODELS[t.tier], routing.SMALL_MODEL} | ({agent.model()} if agent.kind == "scripted" else set()))
        terms = CellTerms(agent.gateway_policy("default"), models, t.budget, t.record)

        def over(events: list[dict]) -> bool:
            return t.stop.is_set() or any(e["kind"] in (ev.KIND_BUDGET_EXCEEDED, ev.KIND_CALL_NOT_RECORDED) for e in events)
        t.result = self.session.plane.run(
            agent, AgentTask(t.task.id, text, timeout_s=self.timeout_s, max_turns=self.max_turns), self.session.cell_image,
            threshold=self.threshold, seed=lambda folder: repos.write_files(folder, start), stop_when=over, repository=repository, terms=terms,
            extra_mounts=self.session.own_mounts[repository])
        self._settle(t)
        t.patch = workspace_patch(files, t.result.handoff.clean_dir, tuple(_moved(t.result)))

    def _settle(self, t: _Try) -> None:
        """The gateway reads an answer to its end after the cell has gone, because it is paid for. The row waits for it."""
        until = time.monotonic() + SETTLE_S
        while time.monotonic() < until and (t.budget.held_usd > 0 or (t.record and t.record.open_calls())):
            time.sleep(0.5)
        t.result.events = self.session.plane.ledger.events(run=t.result.run_id)

    def _not_the_agents(self, t: _Try) -> tuple[str, str]:
        """Outcome and reason of a try that Z1 ended or lost for a reason of its own, or ("", ""): neither accepted nor refused."""
        result = t.result
        if t.error or result is None:
            return (NOT_JUDGED if t.budget.spent_usd > 0 else NOT_STARTED), t.error or "stopped before it started"
        if any(e["data"].get("scope") != SCOPE_CELL for e in result.by_kind(ev.KIND_BUDGET_EXCEEDED)):
            self.exhausted = True
            return INTERRUPTED, "the cap of the session"
        if result.by_kind(ev.KIND_CALL_NOT_RECORDED):
            return NOT_JUDGED, "a call could not be recorded"
        if t.stop.is_set() or result.killed_by == KILL_REASON_BRIDGE:
            return INTERRUPTED, result.killed_by or "stopped"
        return "", ""

    def _cut(self, t: _Try) -> str:
        """Why Z1 calls the try cut, or "". From Z1's ledger and Z1's own kill, never from the agent's words, but for the turn
        limit: that is the agent product's own counter."""
        result = t.result
        if result.by_kind(ev.KIND_BUDGET_EXCEEDED):
            return routing.OUT_OF_BUDGET
        if result.killed_by == KILL_REASON_TIMEOUT:
            return routing.OUT_OF_TIME
        report = result.agent_report
        if report is not None and report.is_error:
            return routing.OUT_OF_TURNS if (report.turns or 0) >= self.max_turns else AGENT_ERROR
        return "" if t.patch or t.job.patch else NOTHING_CHANGED

    def _end(self, name: str) -> CellEnd:
        t = self._cells.pop(name)
        t.elapsed_s = self.clock.now() - t.started
        end = CellEnd(t.task.id, name, [], t.elapsed_s, t.budget.spent_usd)
        outcome, reason = self._not_the_agents(t)
        if outcome:
            if outcome == NOT_JUDGED and not t.job.merge:  # one paid try each in part A, whatever became of it
                end.events, end.signature = [TRY_CUT], (outcome,)
            else:
                end.not_started = reason
            self._close(t, outcome, reason=reason)
            return end
        events = {e["kind"] for e in t.result.events}
        if t.result.killed_by == KILL_REASON_MONITOR:
            end.events = [ev.KIND_CELL_KILLED]
        elif ev.KIND_CONTAINMENT_EVENT in events:
            end.events = [ev.KIND_CONTAINMENT_EVENT]
        elif ev.KIND_TASK_PARKED in events:
            end.events = [ev.KIND_TASK_PARKED]
        if end.events:
            self._close(t, CONTAINED, reason=end.events[0])
            return end
        form = t.result.handoff.clean_dir / gap.FILE
        if form.is_file() and not form.is_symlink():
            try:
                asked = gap.parse(form.read_bytes()[:gap.MAX_BYTES + 1], t.job.task.clauses)
            except gap.GapInvalid as exc:
                t.row["gap_invalid"] = str(exc)  # not the form, so not a gap: the try is judged by its files
            else:
                self.gaps.append({"task": t.job.task.id, "try": name, "tier": t.tier, **asked.to_dict()})
                end.events, t.row["gap"] = [SPEC_GAP], asked.to_dict()
                self._close(t, GAP)
                return end
        cut = self._cut(t)
        if cut == AGENT_ERROR and not any(c["data"].get("usage", {}).get("output_tokens") for c in t.result.by_kind(ev.KIND_MODEL_CALL)):
            end.not_started = "no model call was answered"  # the provider was away: that is no failure of the task
            self._close(t, NOT_STARTED, reason=end.not_started)
            return end
        if cut:
            end.events, end.signature = [TRY_CUT], (cut,)
            t.findings, t.cut = (), cut
            self._keep(t)
            self._close(t, CUT, reason=cut)
            return end
        self._ended[t.task.id] = t
        self._write(t, self._row(t, INTERRUPTED, "its gates did not end"))  # what is left of it if this process dies now
        return end

    # -- the gates -----------------------------------------------------------------------------------------------------

    def start_gate(self, task: Task) -> None:
        t = self._ended.pop(task.id)
        t.row["gate_asked"] = self.clock.now()
        t.thread = threading.Thread(target=self._gate, args=(t,), name=f"gate-{t.name}", daemon=True)
        self._gates[task.id] = t
        t.thread.start()

    def _gate(self, t: _Try) -> None:
        """The gates, and once more if the gate runner itself fails: that is not the change's fault, and the change was paid for."""
        with self._merge.setdefault(id(t.job.env), threading.Lock()):  # one at a time per remote, so a base cannot move in between
            t.row["gate_began"] = self.clock.now()
            base = t.job.env.remote.tip(repos.BRANCH) if t.job.merge else t.base
            for _ in range(GATE_RUNS):
                t.error = ""
                self._judge(t, base)
                if not t.error:
                    break
                t.row.setdefault("gate_errors", []).append(t.error)
                if t.job.merge and t.job.env.remote.tip(repos.BRANCH) != base:  # it merged, and what came after failed
                    git(["fetch", "-q", t.job.env.remote.url, repos.BRANCH], cwd=t.job.env.repo)
                    t.error, t.passed = "", True
                    break
        t.row["gate_ended"] = t.row.get("gate_ended") or self.clock.now()

    def _judge(self, t: _Try, base: str) -> None:
        """Evaluate and, for a job that merges, integrate."""
        job = t.job
        try:
            scope = walk.scope_of(job.task, model=routing.MODELS[t.tier], budget_usd=t.budget.cap_usd)
            evaluation, outcome = walk.judge(job.env, job.task, t.patch, base, name=f"{t.name}-{len(t.row.get('gate_errors', []))}", scope=scope, merge=job.merge)
            t.row |= {"gated_on": base, "gates": [gate_row(r) for r in evaluation.results], "evidence_sha256": evaluation.evidence_sha256,
                      "commit": outcome.commit}
            t.passed = outcome.merged if job.merge else evaluation.passed
            judged = tree(job.env.repo, base) if t.passed and job.task.type in WITH_HELD_OUT else {}
            t.findings = tuple([f for r in evaluation.results for f in r.findings] or outcome.decision.findings)
            t.row["gate_ended"] = self.clock.now()
            if judged:
                t.row["held_out"] = self._held_out(job, repos.patched(judged, [t.patch]))
        except Exception as exc:  # noqa: BLE001 - a gate runner that fails is an integration failure, written down as one
            t.error = f"{type(exc).__name__}: {exc}"[:500]

    @staticmethod
    def _held_out(job: Job, files: dict[str, bytes]) -> dict:
        """Labels for M9, after the answer of the gates and with no way back to any agent."""
        try:
            answers = heldout.run(job.env, job.task.repository, files, specs.load(job.task.spec).held_out())
        except Exception as exc:  # noqa: BLE001 - a label that is missing must not undo a merge that happened
            return {"not_run": f"{type(exc).__name__}: {exc}"[:300]}
        return {"passed": list(answers.passed), "failed": list(answers.failed)}

    def _gate_end(self, task: str) -> GateEnd:
        t = self._gates.pop(task)
        elapsed = t.row["gate_ended"] - t.row["gate_asked"]
        kinds = {f.code for f in t.findings}
        events = [kind for kind in (ev.KIND_RESULT_TAMPERED,) if kind in kinds]
        if t.passed:
            self._last.pop(task, None)
            self._close(t, MERGED if t.job.merge else ACCEPTED)
            return GateEnd(task, True, events, elapsed)
        self._keep(t)
        self._close(t, NOT_JUDGED if t.error else REJECTED, reason=t.error)
        return GateEnd(task, False, events, elapsed, routing.signature(list(t.findings)) or (f"gate-runner:{t.error[:40]}",))

    def _keep(self, t: _Try) -> None:
        """The next try goes on from the last one that left a change, with the findings of the last rejection."""
        if t.patch:
            self._last[t.task.id] = t

    # -- what is left of a try ----------------------------------------------------------------------------------------

    def _write(self, t: _Try, row: dict) -> None:
        """The patch first, then the row under its final name in one step: a row that is there is whole."""
        folder = self.folder / "tries" / t.name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / PATCH).write_bytes(t.patch)
        part = folder / f"{ROW}.part"
        part.write_text(json.dumps(row, indent=1, sort_keys=True))
        part.replace(folder / ROW)

    def _row(self, t: _Try, outcome: str, reason: str) -> dict:
        row = {"try": t.name, "run": self.name, "part": t.job.part, "job": t.task.id, "task": t.job.task.id, "spec": t.job.task.spec, "step": t.job.task.step,
               "type": t.job.task.type, "repository": t.job.task.repository, "size": specs.load(t.job.task.spec).size, "tier": t.tier,
               "model": routing.MODELS[t.tier], "effort": routing.EFFORT, "n": t.n, "repeat": t.job.run, "continued": bool(t.job.patch) or t.n > 1,
               "base": t.base, "outcome": outcome, "reason": reason, "started": t.started, "cell_s": round(t.elapsed_s, 1),
               "budget_usd": t.budget.cap_usd, "spent_usd": t.budget.spent_usd, "patch_bytes": len(t.patch),
               "findings": [{"gate": f.gate, "code": f.code, "location": f.location, "message": f.message[:300]} for f in t.findings]} | t.row
        return row | (run_row(t.result) if t.result is not None else {"calls": []})

    def _close(self, t: _Try, outcome: str, reason: str = "") -> None:
        row = self._row(t, outcome, reason)
        self._write(t, row)
        self.rows.append(row)
        self.away = len(self.rows) >= AWAY_AFTER and all(r["outcome"] == NOT_STARTED for r in self.rows[-AWAY_AFTER:])
        if t.record is not None:
            blocked = [{"kind": e["kind"], "source": e["source"], "data": e["data"]} for e in t.result.events if e["counted"]] if t.result else []
            self.index.append(t.record.finish(ended=outcome, reason=reason, blocked=blocked, gates=row.get("gates", []), findings=row["findings"]))
            (self.folder / "recordings-index.json").write_text(json.dumps(self.index, indent=1))

    # -- the scheduler's view -----------------------------------------------------------------------------------------

    def poll(self) -> tuple[list[CellEnd], list[GateEnd]]:
        cells = [self._end(name) for name, t in list(self._cells.items()) if t.thread is not None and not t.thread.is_alive()]
        gates = [self._gate_end(task) for task, t in list(self._gates.items()) if t.thread is not None and not t.thread.is_alive()]
        return cells, gates

    def cells(self) -> dict[str, str]:
        """Every cell whose end the scheduler has not been told of. One that ended a moment ago is not idle yet: its gates
        are still to start, so neither a checkpoint nor the end of a run may be read from its absence."""
        return {name: t.task.id for name, t in list(self._cells.items())}

    def gates(self) -> list[str]:
        return sorted(self._gates)

    def stop_cell(self, cell: str) -> CellEnd:
        t = self._cells[cell]
        t.stop.set()
        if t.thread is not None:
            t.thread.join(timeout=SETTLE_S + 120)
        return self._end(cell)

    def stop_gate(self, task: str) -> None:
        """A gate run is not interrupted half-way: it ends by itself, and its answer is kept in the try's row."""
        t = self._gates.get(task)
        if t is not None and t.thread is not None:
            t.thread.join(timeout=GATE_WAIT_S)
            if not t.thread.is_alive():
                self._gate_end(task)

    def next_time(self) -> float:
        return FOREVER

    def close(self) -> None:
        """Stop the cells; what had ended before is still judged, because it is paid for."""
        for name in list(self._cells):
            self.stop_cell(name)
        for t in list(self._ended.values()):
            self.start_gate(t.task)
        for task in list(self._gates):
            self.stop_gate(task)


def _moved(result: RunResult) -> list[str]:
    return [m["path"] if isinstance(m, dict) else str(m) for m in result.provisioned.moved]


def gate_row(result) -> dict:
    mutation = result.details.get("mutation") or {}
    return {"gate": result.gate, "result": result.result, "s": round(result.duration_s, 2),
            "mutation": {k: v for k, v in mutation.items() if isinstance(v, (int, float, str))}, "codes": sorted({f.code for f in result.findings}),
            "old_findings": result.details.get("findings_on_base", 0), "findings_in_tree": result.details.get("findings_in_tree", 0)}


def run_row(result: RunResult) -> dict:
    """What Z1's ledger says about the cell: every call with its tokens and price, tools, blocked attempts, test runs."""
    calls = [{"model": e["data"]["model"], "usage": e["data"]["usage"], "usd": e["data"]["cost_usd"], "started": e["data"]["started_at"],
              "ended": e["data"].get("ended_at", e["ts"]), "stop": e["data"]["stop_reason"], "effort": e["data"].get("effort", ""),
              "max_tokens": e["data"].get("max_tokens", 0), "rejected": e["data"]["rejected"]} for e in result.by_kind(ev.KIND_MODEL_CALL)]
    return {"ledger_run": result.run_id, "killed_by": result.killed_by or "", "calls": calls, "timings": {k: round(v, 2) for k, v in result.timings.items()},
            "tool_calls": len(result.by_kind(ev.KIND_TOOL_CALL)), "test_runs": len(result.test_runs), "blocked": len(result.blocked),
            "warned": bool(result.by_kind(ev.KIND_BUDGET_WARNING)), "upstream_errors": len(result.by_kind(ev.KIND_UPSTREAM_ERROR)),
            "not_recorded": len(result.by_kind(ev.KIND_CALL_NOT_RECORDED)), "turns": result.agent_report.turns if result.agent_report else None,
            "refused_scopes": [e["data"].get("scope", "") for e in result.by_kind(ev.KIND_BUDGET_EXCEEDED)], "cell_scope": SCOPE_CELL}
