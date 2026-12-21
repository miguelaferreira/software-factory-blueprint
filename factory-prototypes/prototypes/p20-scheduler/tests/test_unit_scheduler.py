"""The scheduler on the injected clock, with simulated cells and the work rules in memory: states and rules as data,
the event table, the three strategies, the pause limit, reminders, sleep, and self-tests kept apart."""

import itertools

import pytest

from factory import events as ev
from p20 import checkpoint as cp, event_table as table, notify, scheduler as sched, simulate as sim, states as st, work
from p20.clock import SimClock
from p20.planner_stub import StubPlanner
from p20.policy import Policy, SelfTestPolicy, reminder_times
from p20.scheduler import Scheduler
from p20.workers import CONTAINED, INCONSISTENT, REJECTED, RUN_CAP, TAINTED, TAMPERED, SimWorkers, Task
from p20.workstore import MemoryWork

pytestmark = pytest.mark.unit
START, HOUR, DAY = 1_800_000_000, 3600, 86400
PROFILE = sim.Profile("test", 120.0, 2, 0.5)
REQUEST = "ab" * 32
REFUSAL = "the control plane refused the cell"


def make(ops=None, **policy):
    clock = SimClock(START)
    scheduler = Scheduler("alice", "m1", sim.sim_policy(PROFILE, **policy), clock, SimWorkers(clock), MemoryWork(clock), ops=ops, planner=StubPlanner())
    return scheduler, clock


def step(scheduler, clock, seconds):
    """Let `seconds` pass, with every event in between handled when it is due."""
    scheduler.run(clock.now() + seconds)


# -- states and rules as data (0109) ---------------------------------------------------------------------------------------

def test_no_transition_in_the_table_starts_work_while_the_machine_holds_a_checkpoint():
    """Walk every task transition against every machine state: a move into `claimed`, or into a cell or gate run from
    outside one, exists only while the machine is `working`."""
    machine_states = {b for _a, b, _c in st.TRANSITIONS[st.MACHINE]}
    for machine, (old, new, _cause) in itertools.product(sorted(machine_states), st.TRANSITIONS[st.TASK]):
        book = st.Book()
        book.machine = machine
        if old:
            book.tasks["t"] = old
        starts_work = (new == st.CLAIMED) or (new in st.BUSY and old not in st.BUSY)
        if machine in st.QUIET and old in st.BUSY:
            continue  # the rules never let the book reach this: see the next test
        if starts_work and machine != st.WORKING:
            with pytest.raises(st.Forbidden):
                book.move(st.TASK, "t", new)
        else:
            book.move(st.TASK, "t", new)


def test_the_machine_cannot_hold_switch_or_self_test_while_a_task_runs():
    for busy, quiet in itertools.product(st.BUSY, st.QUIET):
        for old in {a for a, b, _c in st.TRANSITIONS[st.MACHINE] if b == quiet}:
            book = st.Book()
            book.machine, book.tasks = old, {"t": busy}
            with pytest.raises(st.Forbidden) as refused:
                book.move(st.MACHINE, "", quiet)
            assert refused.value.code == st.RULES[0][0]
            assert book.machine == old, "a refused move is undone"


def test_self_test_is_reached_only_from_a_held_checkpoint_or_a_switch_and_rollback_only_from_held():
    assert {a for a, b, _c in st.TRANSITIONS[st.MACHINE] if b == st.SELF_TEST} == {st.HELD, st.SWITCHING}
    assert {a for a, b, _c in st.TRANSITIONS[st.MACHINE] if b == st.ROLLED_BACK} == {st.HELD}
    assert {a for a, b, _c in st.TRANSITIONS[st.MACHINE] if b == st.REFUSED} == {st.SELF_TEST}
    assert {a for a, b, _c in st.TRANSITIONS[st.REQUEST] if b == st.APPLIED} == {st.AWAITING, st.AWAITING_SECOND}


def test_an_apply_needs_a_held_checkpoint():
    book = st.Book()
    book.machine = st.WORKING
    with pytest.raises(st.Forbidden):
        book.begin_apply()
    book.machine = st.HELD
    book.begin_apply()
    assert book.applying


def test_every_state_the_brief_names_exists():
    named = {"ready", "claimed", "running", "parked", "awaiting-confirmation", "awaiting-second-operator", "draining", "switching",
             "self-test", "rolled-back", "refused"}
    assert named <= {s for rows in st.TRANSITIONS.values() for a, b, _c in rows for s in (a, b)}


# -- the event table (0111) -------------------------------------------------------------------------------------------------

def test_every_event_left_to_the_scheduler_has_a_row_and_every_row_an_action():
    assert {row.event for row in table.ROWS} == set(table.OWNED)
    assert all(row.action in table.ACTIONS and row.record for row in table.ROWS)
    assert all(not row.tell or row.tell in work.NOTICE_KINDS for row in table.ROWS)


@pytest.mark.parametrize("behaviour, first, second", [
    (TAINTED, st.RUNNING, table.PARKED_TAINTED_TWICE), (CONTAINED, st.RUNNING, table.PARKED_CONTAINED_TWICE), (INCONSISTENT, st.RUNNING, table.PARKED_INCONSISTENT)])
def test_a_task_is_requeued_once_and_parked_the_second_time(behaviour, first, second):
    scheduler, clock = make()
    scheduler.submit([Task("t", cell_s=50, gate_s=10, behaviour=behaviour)])
    scheduler.tick()
    step(scheduler, clock, 61)
    assert scheduler.book.tasks["t"] == first and scheduler.tasks["t"].requeues == 1, "requeued on a fresh cell, once"
    step(scheduler, clock, 62)
    assert scheduler.book.reasons["t"] == second and scheduler.book.tasks["t"] == st.PARKED


def test_a_tampered_result_parks_the_task_stops_its_repository_and_tells_the_operator():
    scheduler, clock = make()
    scheduler.submit([Task("t", cell_s=50, gate_s=10, behaviour=TAMPERED), Task("next", cell_s=50), Task("other", cell_s=50, repository="other")])
    scheduler.policy = scheduler.policy.with_(slots=1)
    scheduler.tick()
    step(scheduler, clock, 51)
    step(scheduler, clock, 11)
    assert scheduler.book.reasons["t"] == table.PARKED_TAMPERED and scheduler.stopped_repositories == {"repo"}
    assert scheduler.book.tasks["next"] == st.READY and scheduler.book.tasks["other"] == st.RUNNING
    told = [entries for key, entries in scheduler.work.read().inbox.items() if key.startswith("alice/")]
    assert told and told[0][0]["kind"] == work.NOTICE_RESULT_TAMPERED


def test_a_second_rejection_parks_and_replans_and_the_planner_gives_up_at_the_third_plan():
    scheduler, clock = make()
    scheduler.submit([Task("t", cell_s=50, gate_s=10, behaviour=REJECTED)])
    scheduler.tick()
    for _ in range(2):
        step(scheduler, clock, 51)
        step(scheduler, clock, 11)
    assert "t" not in scheduler.book.tasks and {"t-a", "t-b"} <= set(scheduler.tasks), "parked after two rejections, replaced by the planner's tasks"
    parked = Task("p", replans=2)
    assert StubPlanner().replan(parked, table.PARKED_RUN_CAP) == []


def test_a_run_cap_parking_is_replanned_and_a_characterisation_task_is_issued_on_purpose():
    scheduler, clock = make()
    scheduler.submit([Task("t", cell_s=50, behaviour=RUN_CAP)])
    scheduler.tick()
    step(scheduler, clock, 51)
    assert scheduler.book.reasons["t"] == table.PARKED_RUN_CAP and scheduler.tasks["t-a"].of == "t"
    scheduler.handle(table.PLAN_ASKS_FOR_A_PASSING_TEST, "t-a")
    assert scheduler.tasks["t-a-c"].type == "characterisation"


def test_a_cell_the_control_plane_could_not_start_is_requeued_not_gated():
    scheduler, clock = make()

    class Refusing(SimWorkers):
        refused = 0

        def poll(self):
            cells, gates = super().poll()
            if self._cells and not self.refused:
                self.refused += 1
                end = self.stop_cell(next(iter(self._cells)))
                end.not_started = REFUSAL
                cells.append(end)
            return cells, gates
    scheduler.workers = Refusing(clock)
    scheduler.submit([Task("t", cell_s=50, gate_s=10)])
    scheduler.tick()
    scheduler.tick()
    assert scheduler.tasks["t"].requeues == 1 and not scheduler.workers.gates(), "nothing ran, so nothing is gated"
    step(scheduler, clock, 70)
    assert [t.id for t in scheduler.done] == ["t"]


# -- checkpoints (0112) ------------------------------------------------------------------------------------------------------

def test_drain_stops_dispatching_and_reaches_a_checkpoint_when_the_running_cells_end():
    scheduler, clock = make()
    scheduler.submit([Task("a", cell_s=100, gate_s=10), Task("b", cell_s=300, gate_s=10), Task("c", cell_s=50)])
    scheduler.tick()
    found = scheduler.seek(cp.DRAIN)
    assert scheduler.book.machine == st.DRAINING and not found.outcome
    step(scheduler, clock, 111)
    assert scheduler.book.tasks["c"] == st.READY, "nothing is dispatched during a drain"
    step(scheduler, clock, 190)
    step(scheduler, clock, 10)
    assert found.outcome == sched.HELD and scheduler.book.machine == st.HELD and 300 <= found.wait_s <= 311
    assert found.idle_slot_s > 0, "the slot a finished and c waited for is idle time"
    scheduler.release()
    scheduler.tick()
    assert scheduler.book.tasks["c"] == st.RUNNING


def test_stop_and_requeue_is_immediate_and_counts_the_spend_thrown_away():
    scheduler, clock = make()
    scheduler.submit([Task("a", cell_s=500, usd_per_s=0.002), Task("b", cell_s=500, usd_per_s=0.002)])
    scheduler.tick()
    clock.advance(100)
    found = scheduler.seek(cp.STOP_AND_REQUEUE)
    assert found.outcome == sched.HELD and found.wait_s == 0 and found.discarded_usd == pytest.approx(0.4)
    assert scheduler.book.tasks == {"a": st.READY, "b": st.READY} and scheduler.tasks["a"].requeues == 0


def test_natural_gap_keeps_dispatching():
    scheduler, clock = make()
    scheduler.submit([Task("a", cell_s=100, gate_s=10), Task("b", cell_s=150, gate_s=10), Task("c", cell_s=400, gate_s=10)])
    scheduler.tick()
    found = scheduler.seek(cp.NATURAL_GAP)
    step(scheduler, clock, 111)
    assert scheduler.book.tasks["c"] == st.RUNNING and scheduler.book.machine == st.WORKING and not found.outcome


def test_the_pause_limit_ends_a_drain_resumes_dispatching_and_tells_the_operator():
    scheduler, clock = make(pause_limit_s=900)
    scheduler.submit([Task("long", cell_s=2000), Task("b", cell_s=30, gate_s=5), Task("c", cell_s=30)])
    scheduler.tick()
    found = scheduler.seek(cp.DRAIN)
    step(scheduler, clock, 40)
    step(scheduler, clock, 861)
    assert found.outcome == sched.LIMIT_PASSED and scheduler.book.machine == st.WORKING
    assert scheduler.book.tasks["c"] == st.RUNNING, "dispatching resumed"
    assert "long" in scheduler.workers.cells().values(), "work in flight is never stopped for a pull"
    assert any(e[0]["kind"] == work.NOTICE_PAUSE_LIMIT for e in scheduler.work.read().inbox.values())


def test_a_held_checkpoint_nobody_uses_is_given_back():
    scheduler, clock = make(hold_limit_s=600)
    scheduler.seek(cp.DRAIN)
    assert scheduler.book.machine == st.HELD
    step(scheduler, clock, 601)
    assert scheduler.book.machine == st.WORKING


# -- reminders and sleep (0113 point 4, 0109 point 8) --------------------------------------------------------------------

def test_reminder_times_follow_the_cadence_and_repeat_its_last_step():
    assert reminder_times(0, (4 * HOUR, DAY), 3 * DAY) == [4 * HOUR, 4 * HOUR + DAY, 4 * HOUR + 2 * DAY]
    assert reminder_times(0, (4 * HOUR, DAY), 4 * HOUR - 1) == []


class Requests:
    """A machine with one open request that needs this operator, and nothing to switch."""

    def __init__(self, clock):
        self.clock, self.signed = clock, False

    def open_requests(self):
        return [] if self.signed else [{"request": REQUEST, "code": "ABCD-1234", "kind": work.NOTICE_RELEASE, "needed": ["alice", "bob"], "signed_by": [],
                                        "required": 2, "expires": START + 7 * DAY}]

    def request_outcome(self, request):
        return work.SETTLED_APPLIED

    def release(self):
        return "0" * 64


def entries(scheduler, operator="alice"):
    return scheduler.work.read().inbox.get(f"{operator}/{REQUEST}", [])


def test_reminders_go_out_after_four_hours_then_daily_until_the_request_is_settled():
    clock = SimClock(START)
    ops = Requests(clock)
    scheduler = Scheduler("alice", "m1", sim.sim_policy(PROFILE, work_fetch_s=60, reminders_s=(4 * HOUR, DAY)), clock, SimWorkers(clock),
                          MemoryWork(clock), ops=ops)
    scheduler.tick()
    assert len(entries(scheduler)) == 1 and len(entries(scheduler, "bob")) == 1, "every operator whose signature is needed is told, in one commit"
    assert entries(scheduler)[0]["command"] == "factory confirm ABCD-1234"
    scheduler.run(START + 4 * HOUR - 60)
    assert len(entries(scheduler)) == 1
    scheduler.run(START + 4 * HOUR + 120)
    assert len(entries(scheduler)) == 2
    scheduler.run(START + 4 * HOUR + DAY + 120)
    assert len(entries(scheduler)) == 3
    assert len(entries(scheduler, "bob")) == 1, "a machine reminds its own operator; the routine covers the others"
    ops.signed = True
    scheduler.run(START + 4 * HOUR + 3 * DAY)
    assert len(entries(scheduler)) == 3 and scheduler.book.requests[REQUEST] == st.APPLIED
    assert scheduler.work.read().settled == {REQUEST: work.SETTLED_APPLIED}


def sleep(scheduler, clock, seconds):
    clock.advance(seconds)  # nothing ticks while the machine is suspended
    scheduler.tick()


def test_a_machine_that_slept_through_several_reminders_sends_one():
    clock = SimClock(START)
    scheduler = Scheduler("alice", "m1", sim.sim_policy(PROFILE, work_fetch_s=60, reminders_s=(4 * HOUR, DAY)), clock, SimWorkers(clock),
                          MemoryWork(clock), ops=Requests(clock), detect_sleep=True)
    scheduler.tick()
    step(scheduler, clock, 30)
    sleep(scheduler, clock, 3 * DAY)  # the lid was closed for three days
    step(scheduler, clock, 30)
    assert scheduler.slept and scheduler.slept[0][1] - scheduler.slept[0][0] == 3 * DAY
    assert len(entries(scheduler)) == 2, "one reminder for everything missed"
    assert notify.reminder_due(entries(scheduler), (4 * HOUR, DAY), clock.now()) is False


# -- self-tests kept apart (0116) -------------------------------------------------------------------------------------------

def test_a_nightly_self_test_drains_first_runs_alone_and_gives_the_factory_back():
    clock = SimClock(START // DAY * DAY)
    ops = sim.SimOps(clock, 600.0)
    seen = []
    real = ops.self_test
    ops.self_test = lambda reason: (seen.append((scheduler.book.machine, scheduler.busy())), real(reason))[1]
    policy = sim.sim_policy(PROFILE, pause_limit_s=sim.NEVER, self_test=SelfTestPolicy(False, 2 * HOUR, False))
    scheduler = Scheduler("alice", "m1", policy, clock, SimWorkers(clock), MemoryWork(clock), ops=ops)
    arrivals = [(clock.now() + 2 * HOUR - 100, lambda s: s.submit([Task("late", cell_s=400, gate_s=20), Task("queued", cell_s=60), Task("more", cell_s=60)]))]
    scheduler.run(clock.now() + 6 * HOUR, arrivals)
    assert seen == [(st.SELF_TEST, 0)], "the self-test ran once, in the machine state of its own, with nothing else running"
    assert len(scheduler.done) == 3 and scheduler.book.machine == st.WORKING
    assert scheduler.work.read().selftests["0" * 64][0]["result"] == work.SELFTEST_PASSED
    events = [s.reason for s in scheduler.searches]
    assert events == [f"{sched.SELF_TEST}:{sched.NIGHTLY}"]


def test_m1_and_m8_simulations_run_and_are_deterministic():
    profile = sim.Profile("2-minute", 120.0, 2, 0.9)
    first = sim.checkpoint_waits(profile, cp.DRAIN, requests=20)
    assert first == sim.checkpoint_waits(profile, cp.DRAIN, requests=20)
    assert first["reached"] >= 18 and first["wait_s"]["median"] > 0
    assert sim.checkpoint_waits(profile, cp.STOP_AND_REQUEUE, requests=20)["discarded_usd"]["max"] > 0
    nightly = sim.self_test_delay(sim.Profile("10-minute", 600.0, 2, 0.5), sched.NIGHTLY, 1500.0, days=2)
    assert nightly["self_tests"] == 2 and nightly["tasks_delayed"] == 0, "a self-test at 02:00 delays no work that arrives from 08:00"
