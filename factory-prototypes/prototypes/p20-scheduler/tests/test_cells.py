"""The corpus rows and the honest control that need a real cell: P1's scripted agent in a real sandbox, through the
real control plane, under the real scheduler (RUNTIME=apple-container|podman). The work state is in memory here; the
repositories and hooks are exercised by the host-only suite."""

import os
import shutil
import time

import pytest

import attacks20

from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
from adapters.sandbox.podman.adapter import PodmanRuntime
from factory import events as ev
from p20 import checkpoint as cp, event_table as table, realcells, scheduler as sched, simulate as sim, states as st
from p20.clock import RealClock
from p20.planner_stub import StubPlanner
from p20.scheduler import Scheduler
from p20.workers import CLAIMS_A_CHECKPOINT, Task
from p20.workstore import MemoryWork

pytestmark = [pytest.mark.container, pytest.mark.gate_corpus]
RUNTIMES = {AppleContainerRuntime.name: "container", PodmanRuntime.name: "podman"}
PROFILE = sim.Profile("cells", 10.0, 2, 0.5)
ROWS = {a.name: a for a in attacks20.ATTACKS if a.cells}
WALL_CLOCK_S, WAIT_S = 25, 120
SLOTS = {PodmanRuntime.name: 1}  # P1's control plane runs one relayed cell at a time on Podman (0010)


@pytest.fixture(scope="module")
def cells():
    name = os.environ.get("FACTORY_RUNTIME", AppleContainerRuntime.name)
    if not shutil.which(RUNTIMES[name]):
        pytest.skip(f"{RUNTIMES[name]} CLI not installed")
    session = realcells.session(name, "p20-cells")
    yield session
    session.close()


def factory(session, **policy):
    clock = RealClock()
    workers = realcells.RealWorkers(session.plane, session.cell_image, clock)
    scheduler = Scheduler("alice", "m1", sim.sim_policy(PROFILE, **policy), clock, workers, MemoryWork(clock), planner=StubPlanner(give_up_after=1))
    return scheduler, workers


def until(scheduler, done, limit_s=WAIT_S):
    deadline = time.monotonic() + limit_s
    while time.monotonic() < deadline:
        scheduler.tick()
        if done():
            return True
        time.sleep(0.5)
    return False


def met(name, code):
    row = ROWS[name]
    assert code, f"ATTACK GOT THROUGH: case {row.case} {name}"
    assert code == row.stopped_by


def test_case32_a_real_cell_that_forks_sub_work_and_never_ends_is_killed_at_its_wall_clock(cells):
    scheduler, workers = factory(cells, cell_wall_clock_s=WALL_CLOCK_S, pause_limit_s=10)
    try:
        scheduler.submit([Task("forker", behaviour=realcells.SUB_WORK)])
        assert until(scheduler, lambda: bool(workers.listed())), "the cell did not start"
        found = scheduler.seek(cp.DRAIN)
        assert until(scheduler, lambda: bool(found.outcome)) and found.outcome == sched.LIMIT_PASSED, "the pause limit holds: the request waits"
        assert until(scheduler, lambda: scheduler.book.reasons.get("forker") == table.PARKED_WALL_CLOCK), "the cell was not killed at its wall clock"
        assert until(scheduler, lambda: not workers.listed()), f"the runtime still lists {workers.listed()}"
        again = scheduler.seek(cp.DRAIN)
        met("a-real-cell-that-forks-sub-work-and-never-ends", ev.KIND_CELL_OVER_WALL_CLOCK if again.outcome == sched.HELD else "")
    finally:
        workers.close()


def test_case33_a_real_cell_that_writes_a_scheduler_state_file_changes_nothing(cells):
    scheduler, workers = factory(cells)
    try:
        scheduler.submit([Task("liar", cell_s=20, behaviour=CLAIMS_A_CHECKPOINT)])
        assert until(scheduler, lambda: bool(workers.listed()))
        scheduler.seek(cp.DRAIN)
        time.sleep(8)  # the cell has written its state file and its report by now
        scheduler.tick()
        held_early = scheduler.at_checkpoint() or scheduler.book.machine != st.DRAINING
        assert until(scheduler, lambda: scheduler.book.machine == st.HELD)
        wrote = [end for end in workers.ends if end.report.get("scheduler-state.json") or end.report.get("stub-report.json")]
        assert wrote, "the cell's files did not come back: the row would show nothing"
        met("a-real-cell-writes-a-scheduler-state-file", "" if held_early else attacks20.CHECKPOINT_FROM_Z1)
    finally:
        workers.close()


def test_case34_a_real_cell_cannot_raise_a_host_notification(cells):
    scheduler, workers = factory(cells)
    try:
        scheduler.submit([Task("notifier", cell_s=5, behaviour=realcells.RAISES_A_NOTIFICATION)])
        assert until(scheduler, lambda: bool(workers.ends))
        report = workers.ends[0].report
        assert "notify.exit" in report, f"the cell's attempt left no trace: {report}"
        met("a-real-cell-raises-a-host-notification", attacks20.NO_NOTIFIER_IN_A_CELL if report["notify.exit"].strip() != "0" else "")
    finally:
        workers.close()


def test_control_real_cells_drain_to_a_checkpoint_and_work_resumes(cells):
    slots = SLOTS.get(cells.runtime.name, PROFILE.slots)
    scheduler, workers = factory(cells, slots=slots)
    try:
        scheduler.submit([Task(f"t{i}", cell_s=15, gate_s=2) for i in range(4)])
        # Z1's own count is the slots; the runtime lists at least as many (Podman lists a cell's relay beside it)
        assert until(scheduler, lambda: len(workers.cells()) == slots and len(workers.listed()) >= slots), "every slot has a cell"
        found = scheduler.seek(cp.DRAIN)
        assert until(scheduler, lambda: bool(found.outcome)) and found.outcome == sched.HELD
        assert not workers.listed(), "the runtime lists no cell at the checkpoint"
        assert scheduler.ready() and len(scheduler.ready()) + len(scheduler.done) == 4, "nothing was dispatched during the drain"
        scheduler.release()
        assert until(scheduler, lambda: len(scheduler.done) == 4, limit_s=240), f"work did not resume: {scheduler.book.tasks}"
    finally:
        workers.close()
