"""The scheduler loop (0109): one Z1 process per operator machine.

It knows its cell slots, claims tasks in the work state and dispatches them, owns every task's, request's and the
machine's state through `states.Book`, seeks a safe checkpoint when asked, and tells operators what waits. It reads its
clock, its workers' own listing and the two repositories; it never reads what a cell says about itself, and it has no
path to a presence key.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from factory import events as ev
from adapters.notifier.interface import Notice
from p20 import checkpoint as cp, event_table as table, notify, selftest, states as st, work
from p20.policy import Policy
from p20.workers import FOREVER, GATE_REJECTED, TRY_CUT, CellEnd, GateEnd, Router, Task

SELF_TEST, OPERATOR = "self-test", "operator"
AFTER_SWITCH, NIGHTLY, EMPTY_QUEUE, ROUTINE_NOTE = "after-switch", "nightly", "empty-queue", "routine-note"  # why a self-test runs
HELD, LIMIT_PASSED = "held", "limit-passed"
SELF_TEST_FILE = "self-test-file-in-a-task-workspace"
CELL_NOT_STARTED, CELL_START_TRIES = "cell-not-started", 5
DAY_S = 86400


def paths_meet(some: tuple[str, ...], others: tuple[str, ...]) -> bool:
    """Whether two lists of allowed paths can name the same file. Patterns are compared by what stands before their first
    wildcard, so the answer errs towards yes."""
    def fixed(path: str) -> tuple[str, bool]:
        head = path.split("*", 1)[0].split("?", 1)[0].split("[", 1)[0]
        return head, head != path
    for one, one_open in map(fixed, some):
        for other, other_open in map(fixed, others):
            if one == other or (one_open and other.startswith(one)) or (other_open and one.startswith(other)):
                return True
    return False


@dataclass
class Seeking:
    """One search for a checkpoint: what M1 and M2 read."""

    strategy: object
    reason: str
    since: float
    busy_at_start: int = 0
    outcome: str = ""
    ended: float = 0.0
    idle_slot_s: float = 0.0  # free slots while work waited, from seeking to the checkpoint or the limit
    discarded_usd: float = 0.0
    discarded_cell_s: float = 0.0

    @property
    def wait_s(self) -> float:
        return self.ended - self.since


@dataclass
class Scheduler:
    operator: str
    machine: str
    policy: Policy
    clock: object
    workers: object
    work: object  # p20.workstore.WorkBase
    ops: object | None = None  # the machine's release operations (sync.MachineOps); None: nothing to switch or self-test
    planner: object | None = None
    router: Router | None = None  # decides after a failed try (0169); None: the event table's counts do
    ledger: object | None = None
    local_channels: list = field(default_factory=list)  # notifier adapters that reach this machine's operator only
    tasks: dict[str, Task] = field(default_factory=dict)
    book: st.Book = field(init=False)
    seeking: Seeking | None = None
    searches: list[Seeking] = field(default_factory=list)
    findings: list[dict] = field(default_factory=list)
    stopped_repositories: set[str] = field(default_factory=set)
    slept: list[tuple[float, float]] = field(default_factory=list)
    detect_sleep: bool = False  # on the real clock: a tick much later than the last means the machine was suspended (0109 point 8)

    def __post_init__(self) -> None:
        self.book = st.Book(self.ledger, f"scheduler-{self.machine}", self.clock)
        self._cell: dict[str, tuple[str, float]] = {}  # task -> (cell, started)
        self._renewed: dict[str, float] = {}
        self._elsewhere: set[str] = set()
        self._ready: list[str] = []
        self._last_tick = 0.0
        self._last_fetch = float("-inf")
        self._held_reported, self._ignored_reported = 0, 0
        self._idle_rate = 0.0
        self._hold_deadline = float("inf")
        self._last_self_test = self.clock.now()
        self._due_notes_seen = 0
        self._told: set[str] = set()
        self._shown: dict[str, int] = {}
        at = self.policy.self_test.nightly_at_s
        start = self.clock.now()
        self._next_nightly = None if at is None else (int(start) // DAY_S * DAY_S + at) + (DAY_S if int(start) % DAY_S >= at else 0)
        self.done: list[Task] = []
        self.self_tests: list[dict] = []
        self.book.move(st.MACHINE, "", st.WORKING)

    # -- what is true now -----------------------------------------------------------------------------------------------

    def at_checkpoint(self) -> bool:
        """No agent cell, no gate run, no apply: by the workers' listing and the book, never by a cell's word."""
        return not self.workers.cells() and not self.workers.gates() and not self.book.applying

    def busy(self) -> int:
        return len(self.workers.cells()) + len(self.workers.gates())

    def ready(self) -> list[str]:
        merged = {t.id for t in self.done}
        return [t for t in self._ready if t not in self._elsewhere and self.tasks[t].repository not in self.stopped_repositories
                and merged.issuperset(self.tasks[t].needs)]

    def in_the_way(self, task: str) -> str:
        """A task at work in the same repository on paths this one may touch as well, or "" (0167)."""
        mine = self.tasks[task]
        return next((o for o in self.book.busy() if o != task and self.tasks[o].repository == mine.repository
                     and paths_meet(self.tasks[o].paths, mine.paths)), "")

    # -- work items -------------------------------------------------------------------------------------------------------

    def submit(self, tasks: list[Task]) -> None:
        """New work items: written to the work state, then known here as `ready`."""
        for task in tasks:
            if not (re.fullmatch(work.NAME, task.id) and task.type in work.TASK_TYPES and task.origin in work.ORIGINS):
                raise ValueError(f"not a task the schema allows: {task.id!r} {task.type!r}")
        self.work.add_tasks([{"id": t.id, "type": t.type, "origin": t.origin, "of": t.of} for t in tasks])
        for task in tasks:
            self.tasks[task.id] = task
            self.book.move(st.TASK, task.id, st.READY)
            self._ready.append(task.id)

    def _close(self, task: str) -> None:
        self._cell.pop(task, None)
        self._renewed.pop(task, None)
        self.book.tasks.pop(task, None)

    def requeue(self, task: str, why: str, count: bool = True) -> None:
        self.book.move(st.TASK, task, st.READY, why)
        self.work.end(task, work.OUTCOME_REQUEUED, self.operator)
        self._cell.pop(task, None)
        self.tasks[task].requeues += int(count)
        self._ready.insert(0, task)

    def park(self, task: str, reason: str) -> None:
        self.book.move(st.TASK, task, st.PARKED, reason)
        self.work.end(task, work.OUTCOME_PARKED, self.operator)
        self._cell.pop(task, None)

    def replan(self, task: str, reason: str) -> list[Task]:
        """Ask the planner for tasks that replace a parked one. Its answer is data: checked by `submit`."""
        if self.planner is None:
            return []
        new = self.planner.replan(self.tasks[task], reason)
        if new:
            self.submit(new)
            self.book.move(st.TASK, task, st.REPLACED, reason)
            self.book.log(ev.KIND_TASK_REPLANNED, task=task, reason=reason, into=[t.id for t in new])
            self._close(task)
        return new

    # -- the events earlier prototypes left to the scheduler (0111) -----------------------------------------------------

    def handle(self, event: str, task: str, signature: tuple[str, ...] = ()) -> str:
        """Apply the table's row for `event` to `task`. Returns the action taken ("" if the event has no row)."""
        row = table.row_for(event)
        if not row.event:
            return ""
        t = self.tasks[task]
        self.book.log(ev.KIND_EVENT_OWNED, event=event, task=task, action=row.action, record=row.record)
        told = False
        if row.action in (table.REPLAN, table.KILL_AND_REPLAN):
            self.park(task, row.reason)
            self.replan(task, row.reason)
        elif row.action == table.REQUEUE_THEN_PARK:
            if event in (GATE_REJECTED, TRY_CUT) and self.router is not None:
                t.rejections += 1
                again = self.router.again(task, signature)
            elif event == GATE_REJECTED:
                t.rejections += 1
                again = t.rejections < self.policy.rejections_before_parking
            else:
                again = t.requeues < self.policy.requeue_limit
            if again:
                self.requeue(task, event)
            else:
                self.park(task, row.reason)
                told = bool(row.tell)
                if event == GATE_REJECTED:
                    self.replan(task, row.reason)
        elif row.action == table.PARK_AND_STOP_REPOSITORY:
            self.park(task, row.reason)
            self.stopped_repositories.add(t.repository)
            told = True
        elif row.action == table.PARK:
            self.park(task, row.reason)
        elif row.action == table.DROP:
            if task in self._cell and self._cell[task][0] in self.workers.cells():
                self.workers.stop_cell(self._cell[task][0])
            self.book.move(st.TASK, task, st.DROPPED, event)
            self._close(task)
        elif row.action == table.FINDING:
            self.findings.append({"finding": event, "task": task, "at": self.clock.now()})
        elif row.action == table.ISSUE and self.planner is not None:
            self.submit([self.planner.characterisation(t)])
        if told and row.tell:
            self.notice(row.tell, f"{t.repository}/{task}")
        return row.action

    def _cell_ended(self, end: CellEnd) -> None:
        if self.book.state(st.TASK, end.task) != st.RUNNING:
            return
        if end.not_started:  # the control plane refused or failed to start the cell: nothing ran, so there is nothing to gate
            self.book.log(ev.KIND_CELL_START_REFUSED, task=end.task, reason=end.not_started[:200])
            if self.tasks[end.task].requeues < CELL_START_TRIES:
                self.requeue(end.task, CELL_NOT_STARTED)
            else:
                self.park(end.task, CELL_NOT_STARTED)
            return
        self.tasks[end.task].finished = self.clock.now()
        for event in end.events:  # what Z1's ledger holds for the run; `end.report` is the cell's own word and is not read
            if self.handle(event, end.task, end.signature):
                return
        self.book.move(st.TASK, end.task, st.GATING)
        self.workers.start_gate(self.tasks[end.task])

    def _gate_ended(self, end: GateEnd) -> None:
        if self.book.state(st.TASK, end.task) != st.GATING:
            return
        for event in end.events:
            if self.handle(event, end.task):
                return
        if not end.passed:
            self.handle(GATE_REJECTED, end.task, end.signature)
            return
        self.book.move(st.TASK, end.task, st.DONE)
        self.work.end(end.task, work.OUTCOME_DONE, self.operator)
        self.tasks[end.task].finished = self.clock.now()
        self.done.append(self.tasks[end.task])
        self._close(end.task)

    def _wall_clock(self) -> None:
        now = self.clock.now()
        for cell, task in sorted(self.workers.cells().items()):
            if now - self._cell.get(task, ("", now))[1] > self.policy.cell_wall_clock_s:
                self.workers.stop_cell(cell)
                self.book.log(ev.KIND_CELL_OVER_WALL_CLOCK, task=task, cell=cell, limit_s=self.policy.cell_wall_clock_s)
                self.handle(ev.KIND_CELL_OVER_WALL_CLOCK, task)

    # -- telling the operator (0113) -------------------------------------------------------------------------------------

    def _send(self, operator: str, subject: str, kind: str, command: str = work.COMMANDS[0]) -> None:
        """One more entry in an operator's inbox in the work state. What this machine shows its own operator is read
        back from there (`_show_inbox`), so both channels say the same four fields."""
        notice = notify.build(operator, subject, kind, command)
        self.work.tell(operator, subject, kind, notice.code, command)
        self.book.log(ev.KIND_OPERATOR_NOTIFIED, channel="work-inbox", operator=operator, subject=subject[:16], notice=kind, code=notice.code)

    def _show_inbox(self, state: work.WorkState) -> None:
        """Show this machine's operator every inbox entry of theirs it has not shown yet, whoever wrote it: this
        machine, another operator's factory, or the reminder routine."""
        for key, entries in sorted(state.inbox.items()):
            operator, subject = key.split("/", 1)
            if operator != self.operator or subject in state.settled:
                continue
            for entry in entries[self._shown.get(subject, 0):]:
                notice = Notice(operator, subject, entry["kind"], entry["code"], entry["command"])
                for channel in self.local_channels:
                    if channel.send(notice):
                        self.book.log(ev.KIND_OPERATOR_NOTIFIED, channel=channel.name, operator=operator, subject=subject[:16],
                                      notice=notice.kind, code=notice.code, n=entry["n"])
            self._shown[subject] = len(entries)

    def notice(self, kind: str, about: str, command: str = work.COMMANDS[3]) -> None:
        """A notice for this machine's operator that is not about a request (a policy or security event)."""
        self._send(self.operator, notify.subject_of(kind, about), kind, command)
        self._show_inbox(self.work.read())

    def _requests(self, state: work.WorkState) -> None:
        """Park new requests for every operator whose signature is needed, follow the known ones, complete the inbox."""
        if self.ops is None:
            return
        open_now = {r["request"]: r for r in self.ops.open_requests()}
        for request, r in open_now.items():
            known = self.book.state(st.REQUEST, request)
            if known == st.NEW:
                self.book.move(st.REQUEST, request, st.AWAITING)
                known = st.AWAITING
            if known == st.AWAITING and r["signed_by"] and r["needed"]:
                self.book.move(st.REQUEST, request, st.AWAITING_SECOND)
            missing = [o for o in r["needed"] if not state.inbox.get(f"{o}/{request}")]
            if request not in state.waiting or missing:
                self.work.park_request(request, r["code"], r["kind"], sorted(set(r["needed"]) | set(r["signed_by"])) if request not in state.waiting
                                       else missing, r["expires"])
        for request, known in list(self.book.requests.items()):
            if request in open_now or known not in (st.AWAITING, st.AWAITING_SECOND):
                continue
            outcome = self.ops.request_outcome(request)
            self.book.move(st.REQUEST, request, {"applied": st.APPLIED, "rejected": st.REJECTED, "expired": st.EXPIRED}.get(outcome, st.LAPSED))
            self.work.settle(request, outcome if outcome in work.SETTLED else "lapsed")
        state = self.work.read()
        for request, r in open_now.items():  # reminders for this machine's operator, from the records' times
            entries = state.inbox.get(f"{self.operator}/{request}", [])
            if self.operator in r["needed"] and notify.reminder_due(entries, self.policy.reminders_s, self.clock.now()):
                self._send(self.operator, request, r["kind"])

    # -- the work state: claims of others, the pause, routine notes ----------------------------------------------------

    def _sync_work(self) -> None:
        now = self.clock.now()
        if now - self._last_fetch < self.policy.work_fetch_s:
            return
        self._last_fetch = now
        state = self.work.read()
        self._report_the_reader(state)
        self._elsewhere = {t for t in self._ready if not state.claimable(t) and t in state.tasks}
        for task in list(self._cell):
            claim = state.live_claim(task)
            if not claim or claim["holder"] != self.operator:  # it expired while this machine was away, or is someone else's
                self.handle(ev.KIND_CLAIM_EXPIRED, task)
        if state.paused() and self.book.machine == st.WORKING:
            self.book.move(st.MACHINE, "", st.PAUSED)
            self.book.log(ev.KIND_PAUSE_SEEN)
        elif not state.paused() and self.book.machine == st.PAUSED:
            self.book.move(st.MACHINE, "", st.WORKING)
        for name in work.ROUTINES:
            recent = [n for n in state.notes if n["routine"] == name and n["time"] > now - 3600]
            if len(recent) > self.policy.routine_notes_per_hour and not state.paused(f"routine:{name}"):
                self.work.pause(f"routine:{name}", "routine-run-rate")
                self.book.log(ev.KIND_ROUTINE_PAUSED, routine=name, notes=len(recent))
                self.notice("routine-paused", name)
        if self.ops is not None and hasattr(self.ops, "fetch"):
            self._fetch_confirmations()
        self._requests(state)
        self._show_inbox(self.work.read())

    def _report_the_reader(self, state: work.WorkState) -> None:
        """Ledger events for what the reader refused to follow or to count (0118): once each."""
        held = getattr(self.work, "held", [])
        for entry in held[self._held_reported:]:
            self.book.log(ev.KIND_WORK_TIP_HELD, code=entry["code"], served=entry["served"][:12], kept=entry["kept"][:12])
        self._held_reported = len(held)
        for entry in state.ignored[self._ignored_reported:]:
            self.book.log(ev.KIND_ROUTINE_NOTE_IGNORED, code=entry["code"], commit=entry["commit"][:12])
        self._ignored_reported = max(self._ignored_reported, len(state.ignored))

    def _fetch_confirmations(self) -> None:
        """0114 point 2: fetching and verifying need no checkpoint. A refused pull and a waiting pull are told once."""
        try:
            fetched = self.ops.fetch()
        except Exception as exc:  # noqa: BLE001 - PullRefused, or a host that cannot be reached: the machine stays as it is
            code = getattr(exc, "code", "")
            if code and code not in self._told:
                self._told.add(code)
                self.notice("pull-refused", code, work.COMMANDS[1])
            return
        newest = fetched["pending"][-1]["release"] if fetched["pending"] else ""
        if newest and newest not in self._told:
            self._told.add(newest)
            self.notice("pull-waiting", newest, work.COMMANDS[1])

    def _renew(self) -> None:
        now = self.clock.now()
        for task in list(self._cell):
            if now - self._renewed.get(task, now) >= self.policy.claim_renew_s:
                self._renewed[task] = now
                if not self.work.renew(task, self.operator, self.policy.claim_ttl_s):
                    self.handle(ev.KIND_CLAIM_EXPIRED, task)

    # -- checkpoints (0112) ------------------------------------------------------------------------------------------------

    def seek(self, strategy: str = cp.DRAIN, reason: str = OPERATOR) -> Seeking:
        """Start seeking a checkpoint. The answer is in the returned record's `outcome`, once it has one."""
        if self.seeking is not None:
            return self.seeking
        self.seeking = Seeking(cp.STRATEGIES[strategy](), reason, self.clock.now(), self.busy())
        self.book.log(ev.KIND_CHECKPOINT_SOUGHT, strategy=strategy, reason=reason, busy=self.busy())
        if self.book.machine == st.HELD:
            self._reached()
        else:
            self.seeking.strategy.begin(self)
            self._check_seek()
        return self.searches[-1] if self.seeking is None else self.seeking

    def _reached(self) -> None:
        found, self.seeking = self.seeking, None
        found.outcome, found.ended = HELD, self.clock.now()
        self.searches.append(found)
        if self.book.machine != st.HELD:
            self.book.move(st.MACHINE, "", st.HELD)
        self._hold_deadline = self.clock.now() + self.policy.hold_limit_s
        self.book.log(ev.KIND_CHECKPOINT_REACHED, strategy=found.strategy.name, wait_s=round(found.wait_s, 1), idle_slot_s=round(found.idle_slot_s, 1))

    def _check_seek(self) -> None:
        found = self.seeking
        if found is None:
            return
        if self.book.machine in (st.WORKING, st.DRAINING) and self.at_checkpoint():
            self._reached()
        elif self.clock.now() - found.since >= self.policy.pause_limit_s:
            self.seeking = None
            found.outcome, found.ended = LIMIT_PASSED, self.clock.now()
            self.searches.append(found)
            if self.book.machine == st.DRAINING:
                self.book.move(st.MACHINE, "", st.WORKING)
            self.book.log(ev.KIND_PAUSE_LIMIT_PASSED, strategy=found.strategy.name, limit_s=self.policy.pause_limit_s,
                          still_running=sorted(self.workers.cells().values()) + self.workers.gates())
            if found.reason == OPERATOR:
                self.notice("pause-limit-passed", f"{found.since}")

    def release(self) -> None:
        """Give the checkpoint up: dispatching resumes."""
        if self.book.machine == st.HELD:
            self.book.move(st.MACHINE, "", st.WORKING)
            self._hold_deadline = float("inf")

    def extend_hold(self) -> None:
        self._hold_deadline = self.clock.now() + self.policy.hold_limit_s

    # -- what happens only at a held checkpoint (0114, 0116) ------------------------------------------------------------

    def self_test(self, reason: str) -> dict:
        """Run the self-test flow alone. The table allows `self-test` only from `held` or `switching`."""
        self.book.move(st.MACHINE, "", st.SELF_TEST)
        self.book.log(ev.KIND_SELF_TEST_STARTED, reason=reason)
        suspend, resume = getattr(self.workers, "suspend", None), getattr(self.workers, "resume", None)
        if suspend:
            suspend()
        try:
            result = self.ops.self_test(reason)
        finally:
            if resume:
                resume()
        self._last_tick = self.clock.now()  # the flow blocked this loop on purpose: that is not the machine sleeping
        self._last_self_test = self.clock.now()
        self.self_tests.append({"at": self.clock.now(), "reason": reason, "passed": result["passed"], "wall_s": result["wall_s"]})
        self.book.log(ev.KIND_SELF_TEST_FINISHED, reason=reason, passed=result["passed"], wall_s=round(result["wall_s"], 1),
                      capped=result.get("capped", False))
        self.work.record_selftest(self.ops.release(), self.machine, "capped" if result.get("capped") else "passed" if result["passed"] else "failed",
                                  int(result["wall_s"]))
        return result

    def switch(self) -> dict:
        """Switch to the approved release, self-test it, and go back on its own if the self-test fails (0114 point 8)."""
        self.book.move(st.MACHINE, "", st.SWITCHING)
        switched = self.ops.switch()
        self._last_tick = self.clock.now()
        self.book.log(ev.KIND_RELEASE_SWITCHED, left=switched["left"], to=switched["to"])
        result = self.self_test(AFTER_SWITCH)
        if not result["passed"]:
            self.book.move(st.MACHINE, "", st.REFUSED, "self-test-failed")
            self.ops.go_back("self-test-failed")
            self.book.move(st.MACHINE, "", st.HELD)
            self.book.log(ev.KIND_RELEASE_REFUSED, release=switched["to"], back_to=switched["left"])
            self.notice("release-refused", switched["to"])
            return switched | result | {"refused": True}
        self.book.move(st.MACHINE, "", st.HELD)
        return switched | result | {"refused": False}

    def roll_back(self) -> dict:
        """One step back, locally, because the operator said so. There is no other caller and no signal argument."""
        self.book.move(st.MACHINE, "", st.ROLLED_BACK, "operator")
        try:
            went = self.ops.go_back("operator")
        finally:
            self.book.move(st.MACHINE, "", st.HELD)
        return went

    def apply(self, request: str) -> dict:
        self.book.begin_apply()
        try:
            return self.ops.apply(request)
        finally:
            self.book.end_apply()
            self._last_tick = self.clock.now()

    def _self_test_due(self) -> None:
        if self.ops is None or self.seeking is not None or self.book.machine != st.WORKING:
            return
        rule, now = self.policy.self_test, self.clock.now()
        due = ""
        if self._next_nightly is not None and now >= self._next_nightly:
            due = NIGHTLY
            while self._next_nightly <= now:
                self._next_nightly += DAY_S
        elif rule.on_empty_queue and not self.ready() and not self.busy() and now - self._last_self_test >= rule.interval_s:
            due = EMPTY_QUEUE
        else:
            notes = self.work.read().selftests_due
            if len(notes) > self._due_notes_seen:
                self._due_notes_seen, due = len(notes), ROUTINE_NOTE
        if due:
            self.seek(cp.DRAIN, f"{SELF_TEST}:{due}")

    def _scheduled_self_test(self) -> None:
        last = self.searches[-1] if self.searches else None
        if self.book.machine == st.HELD and last is not None and last.reason.startswith(SELF_TEST) and last.outcome == HELD \
                and not getattr(last, "ran", False):
            last.ran = True
            result = self.self_test(last.reason)
            self.book.move(st.MACHINE, "", st.HELD)
            if not result["passed"]:
                self.notice("release-refused", f"{self.ops.release()}:{last.reason}")
            self.release()

    # -- dispatch ----------------------------------------------------------------------------------------------------------

    def _dispatch(self) -> None:
        if self.book.machine != st.WORKING or (self.seeking is not None and not self.seeking.strategy.dispatches):
            return
        for task in self.ready():
            if self.busy() >= self.policy.slots:
                break
            if self.in_the_way(task):  # asked for each start: the task dispatched a moment ago counts
                continue
            decoy = selftest.workspace_problem(list(self.tasks[task].workspace))
            if decoy:  # 0116 point 2: decoys and canaries exist only in a self-test's own cells
                self._ready.remove(task)
                self.findings.append({"finding": SELF_TEST_FILE, "task": task, "file": decoy, "at": self.clock.now()})
                self.book.log(ev.KIND_TRANSITION_REFUSED, subject=st.TASK, id=task, old=st.READY, to=st.CLAIMED, code=SELF_TEST_FILE)
                continue
            if not self.work.claim(task, self.operator, self.policy.claim_ttl_s):
                self._elsewhere.add(task)
                self.book.log(ev.KIND_CLAIM_LOST, task=task)
                continue
            self._ready.remove(task)
            self.book.move(st.TASK, task, st.CLAIMED)
            cell = self.workers.start_cell(self.tasks[task])
            now = self.clock.now()
            self._cell[task], self._renewed[task] = (cell, now), now
            self.tasks[task].started = self.tasks[task].started or now
            self.book.move(st.TASK, task, st.RUNNING)

    # -- the loop ------------------------------------------------------------------------------------------------------------

    def tick(self) -> None:
        now = self.clock.now()
        if self.detect_sleep and self._last_tick and now - self._last_tick > self.policy.sleep_gap_s:
            self.slept.append((self._last_tick, now))  # the process was suspended: everything due is recomputed from the records
            self.book.log(ev.KIND_MACHINE_SLEPT, since=self._last_tick, gap_s=round(now - self._last_tick, 1))
            self._last_fetch = float("-inf")
        if self.seeking is not None and self._last_tick:
            self.seeking.idle_slot_s += self._idle_rate * (now - self._last_tick)
        cells, gates = self.workers.poll()
        for cell_end in cells:
            self._cell_ended(cell_end)
        for gate_end in gates:
            self._gate_ended(gate_end)
        self._wall_clock()
        self._sync_work()
        self._check_seek()
        if self.book.machine == st.HELD and now >= self._hold_deadline:
            self.release()  # whoever asked for the checkpoint went away
        self._self_test_due()
        self._scheduled_self_test()
        self._dispatch()
        self._renew()
        self._idle_rate = float(min(max(0, self.policy.slots - self.busy()), len(self.ready())))
        self._last_tick = now

    def next_time(self) -> float:
        """The next moment something is due, for a clock that jumps; FOREVER when nothing is."""
        now, times = self.clock.now(), []
        times.append(self.workers.next_time())
        if self.seeking is not None:
            times.append(self.seeking.since + self.policy.pause_limit_s)
        if self._hold_deadline != float("inf"):
            times.append(self._hold_deadline)
        for task, (_cell, started) in self._cell.items():
            times.append(started + self.policy.cell_wall_clock_s + 1)
            times.append(self._renewed.get(task, now) + self.policy.claim_renew_s)
        if self.policy.work_fetch_s < DAY_S * 365 and (self._cell or self.book.requests or self.ops is not None):
            times.append(self._last_fetch + self.policy.work_fetch_s if self._last_fetch != float("-inf") else now)
        if self.ops is not None and self._next_nightly is not None:
            times.append(self._next_nightly)
        return min([t for t in times if t > now], default=FOREVER)

    def run(self, until: float, arrivals: list[tuple[float, object]] | None = None) -> None:
        """Tick until `until`. `arrivals` are (time, callable(scheduler)) in time order: work or requests that arrive."""
        arrivals = list(arrivals or [])
        while True:
            while arrivals and arrivals[0][0] <= self.clock.now():
                arrivals.pop(0)[1](self)
            self.tick()
            if self.clock.now() >= until:
                return
            self.clock.wait_until(min(self.next_time(), arrivals[0][0] if arrivals else FOREVER, until))
