"""The three remote routines against the stand-in host, on the injected clock (0115)."""

import json

import pytest

import lab
from teststate import ALICE, BOB

from p20 import routines, work

pytestmark = pytest.mark.unit
POLICY = json.loads((lab.ROOT / "prototypes" / "p20-scheduler" / "policy.json").read_text())
HOUR, DAY = 3600, 86400
REQUEST, CODE = "cd" * 32, "ABCD-1234"


def run(host, name):
    host.tick()
    return routines.run(name, host.work.url, host.routine_private, int(host.clock.now()), POLICY)


def test_the_routines_module_imports_nothing_from_the_factory():
    source = (lab.ROOT / "prototypes" / "p20-scheduler" / "src" / "p20" / "routines.py").read_text()
    imported = {line.split()[1].split(".")[0] for line in source.splitlines() if line.startswith(("import ", "from "))}
    assert imported <= {"__future__", "argparse", "hashlib", "json", "os", "subprocess", "sys", "tempfile", "time", "pathlib"}


def test_the_reminder_sweep_reminds_every_operator_while_every_machine_sleeps(host):
    a = host.machine(ALICE)
    a.work.park_request(REQUEST, CODE, work.NOTICE_RELEASE, [ALICE, BOB], int(host.clock.now()) + 7 * DAY)
    assert run(host, work.ROUTINE_REMINDERS)["outcome"] == routines.NOTHING_DUE
    host.clock.advance(4 * HOUR + 60)
    assert run(host, work.ROUTINE_REMINDERS) | {"commit": ""} == {"routine": work.ROUTINE_REMINDERS, "outcome": routines.WROTE, "notes": 2, "steps": 3, "commit": ""}
    state = a.work.read()
    assert [len(state.inbox[f"{o}/{REQUEST}"]) for o in (ALICE, BOB)] == [2, 2] and state.inbox[f"{BOB}/{REQUEST}"][1]["by"] == work.ROUTINE_REMINDERS
    assert run(host, work.ROUTINE_REMINDERS)["outcome"] == routines.UNCHANGED, "its own commit is not among its inputs"
    host.clock.advance(3 * DAY)
    assert run(host, work.ROUTINE_REMINDERS)["notes"] == 2, "one reminder each for three missed days"
    a.work.settle(REQUEST, work.SETTLED_APPLIED)
    host.clock.advance(2 * DAY)
    assert run(host, work.ROUTINE_REMINDERS)["outcome"] == routines.NOTHING_DUE


def test_the_self_test_due_trigger_asks_once_per_interval(host):
    a = host.machine(ALICE)
    release = host.confirmation.flow.state().control.release
    a.work.record_selftest(release, "m1", work.SELFTEST_PASSED, 1500)
    assert run(host, work.ROUTINE_SELF_TEST_DUE)["outcome"] == routines.NOTHING_DUE
    host.clock.advance(DAY + 60)
    assert run(host, work.ROUTINE_SELF_TEST_DUE)["notes"] == 1
    assert run(host, work.ROUTINE_SELF_TEST_DUE)["outcome"] == routines.UNCHANGED
    due = a.work.read().selftests_due
    assert len(due) == 1 and due[0]["release"] == release


def test_a_paused_routine_does_nothing_and_a_reader_ignores_a_note_the_records_contradict(host):
    a = host.machine(ALICE)
    a.work.add_tasks([{"id": "t1", "type": work.TYPE_FEATURE}])
    a.work.claim("t1", ALICE, 600)
    a.work.pause(work.PAUSE_SCOPES[1], work.PAUSE_ROUTINE_RUN_RATE)  # the claim-expiry routine alone
    host.clock.advance(700)
    assert run(host, work.ROUTINE_CLAIM_EXPIRY)["outcome"] == routines.PAUSED
    assert not a.work.read().claimable("t1")


def test_the_workflow_runs_only_on_a_schedule_or_by_hand_and_declares_a_timeout():
    text = (lab.ROOT / "prototypes" / "p20-scheduler" / "workflows" / "routines.yml").read_text()
    triggers = text.split("\non:", 1)[1].split("\njobs:", 1)[0]
    assert "workflow_dispatch" in triggers and "schedule" in triggers and "push" not in triggers and "pull_request" not in triggers
    assert "timeout-minutes: 3" in text and "ANTHROPIC" not in text.upper() and "model" not in text.lower()
