"""How a try ends: what the agent did, and what Z1 did to it, are never the same outcome (0167, 0172)."""

import json
import threading
from types import SimpleNamespace

import pytest

from factory import events as ev, task_types as types
from factory.gateway import SCOPE_CELL, SCOPE_SESSION, Budget
from factory.orchestrator import KILL_REASON_BRIDGE, KILL_REASON_TIMEOUT, KILL_REASON_TRIGGER, RunResult
from adapters.agent.interface import AgentReport, AgentTask
from p2 import gap, router as routing, specs, workers as w
from p20.clock import RealClock
from p20.workers import SPEC_GAP, TRY_CUT

pytestmark = pytest.mark.unit
TASK = next(t for t in specs.all_tasks() if t.type == types.FEATURE)
JOB, SPENT, PATCH = "one-job", 0.4, b"a patch"
ANSWERED = {"model": "m", "usage": {"output_tokens": 5}, "cost_usd": SPENT, "started_at": 0.0, "stop_reason": "end_turn", "rejected": False}
FORM = json.dumps({"clause": TASK.clauses[0], "question": "Which?", "options": ["a", "b"]})


def event(kind, **data):
    return {"kind": kind, "data": data, "ts": 1.0, "source": "gateway", "counted": False}


@pytest.fixture
def crew(tmp_path):
    session = SimpleNamespace(plane=SimpleNamespace(runtime=SimpleNamespace(has_host_bridge=lambda: True)))

    def make(merge=False):
        jobs = {JOB: w.Job(TASK, None, "base", merge=merge)}
        return w.AgentWorkers(session, RealClock(), jobs, routing.OneTry({JOB: routing.T2}), "run", record=False, runs=tmp_path)
    return make


def ended(crew, tmp_path, *, events=(), killed_by=None, patch=PATCH, spent=SPENT, error="", report=None, form="", stopped=False, result=True):
    budget = Budget(1.5)
    budget.charge(spent)
    found = w._Try(SimpleNamespace(id=JOB), crew.jobs[JOB], "the-try", routing.T2, 1, "base", budget, None, 0.0, patch=patch, error=error)
    clean = tmp_path / "clean"
    clean.mkdir()
    if form:
        (clean / gap.FILE).write_text(form)
    if result:
        found.result = RunResult("run", "cell", "net", "agent", AgentTask(JOB, "x"), killed_by=killed_by, agent_report=report,
                                 events=[event(ev.KIND_MODEL_CALL, **ANSWERED), *events], handoff=SimpleNamespace(clean_dir=clean))
    if stopped:
        found.stop.set()
    found.thread = threading.Thread()
    crew._cells["the-try"] = found
    return crew._end("the-try")


def row(tmp_path):
    return json.loads((tmp_path / "run" / "tries" / "the-try" / w.ROW).read_text())


OVER_OWN = event(ev.KIND_BUDGET_EXCEEDED, scope=SCOPE_CELL)
OVER_CAP = event(ev.KIND_BUDGET_EXCEEDED, scope=SCOPE_SESSION)
FAILED = AgentReport(is_error=True, turns=3) if "is_error" in AgentReport.__dataclass_fields__ else None


@pytest.mark.parametrize("given, reason", [
    ({"events": [OVER_OWN], "killed_by": KILL_REASON_TRIGGER}, routing.OUT_OF_BUDGET), ({"killed_by": KILL_REASON_TIMEOUT}, routing.OUT_OF_TIME),
    ({"patch": b""}, w.NOTHING_CHANGED), ({"report": FAILED}, w.AGENT_ERROR)])
def test_what_the_agent_ran_into_is_a_cut_try(crew, tmp_path, given, reason):
    end = ended(crew(), tmp_path, **given)
    assert (end.events, end.signature, row(tmp_path)["outcome"], row(tmp_path)["reason"]) == ([TRY_CUT], (reason,), w.CUT, reason)


@pytest.mark.parametrize("given", [{"stopped": True, "killed_by": KILL_REASON_TRIGGER}, {"stopped": True, "patch": b""}, {"killed_by": KILL_REASON_BRIDGE},
                                   {"events": [OVER_CAP], "killed_by": KILL_REASON_TRIGGER}])
def test_what_z1_stopped_is_interrupted_and_never_a_failure(crew, tmp_path, given):
    found = crew(merge=True)
    end = ended(found, tmp_path, **given)
    assert end.not_started and end.events == [] and row(tmp_path)["outcome"] == w.INTERRUPTED and row(tmp_path)["spent_usd"] == SPENT
    assert found.exhausted is (OVER_CAP in given.get("events", []))


@pytest.mark.parametrize("given", [{"error": "RuntimeError: network busy"}, {"error": "x", "result": False}, {"events": [event(ev.KIND_CALL_NOT_RECORDED)]}])
def test_a_paid_try_that_z1_lost_is_not_paid_for_again_in_part_a(crew, tmp_path, given):
    end = ended(crew(), tmp_path, **given)
    assert end.events == [TRY_CUT] and not end.not_started and row(tmp_path)["outcome"] == w.NOT_JUDGED


def test_in_part_b_it_goes_back_in_line_without_counting_as_a_failure(crew, tmp_path):
    assert ended(crew(merge=True), tmp_path, error="RuntimeError: network busy").not_started


def test_a_try_that_never_started_cost_nothing(crew, tmp_path):
    assert ended(crew(), tmp_path, error="CellStartRefused: x", spent=0.0, result=False).not_started
    assert row(tmp_path)["outcome"] == w.NOT_STARTED


def test_four_that_do_not_start_end_the_run(crew, tmp_path):
    found = crew()
    for _ in range(w.AWAY_AFTER):
        assert not found.away
        ended(found, tmp_path, error="x", spent=0.0, result=False)
        (tmp_path / "clean").rmdir()
    assert found.away


def test_a_form_ends_the_try_as_a_gap_and_a_bad_one_does_not(crew, tmp_path):
    found = crew()
    assert ended(found, tmp_path, form=FORM).events == [SPEC_GAP] and row(tmp_path)["gap"]["question"] == "Which?"
    (tmp_path / "clean" / gap.FILE).unlink()
    (tmp_path / "clean").rmdir()
    assert ended(found, tmp_path, form="not a form").events == []


def test_a_try_that_waits_for_its_gates_has_a_row_already(crew, tmp_path):
    assert ended(crew(), tmp_path).events == []
    assert (row(tmp_path)["outcome"], row(tmp_path)["spent_usd"]) == (w.INTERRUPTED, SPENT)
    assert (tmp_path / "run" / "tries" / "the-try" / w.PATCH).read_bytes() == PATCH
