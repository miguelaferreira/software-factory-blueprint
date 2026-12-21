"""The three remote routines against the stand-in host, on the injected clock (0115)."""

import json

import pytest

import lab
from teststate import ALICE, BOB

from p14.gitutil import git
from p20 import routines, scratch, work

pytestmark = pytest.mark.unit
OTHER_TRIGGERS = ("schedule", "push", "pull_request")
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


def test_the_workflow_runs_by_hand_only_and_declares_a_timeout():
    text = (lab.ROOT / "prototypes" / "p20-scheduler" / "workflows" / "routines.yml").read_text()
    triggers = text.split("\non:", 1)[1].split("\njobs:", 1)[0]
    assert "workflow_dispatch" in triggers and all(trigger not in triggers for trigger in OTHER_TRIGGERS)
    assert "timeout-minutes: 3" in text and "ANTHROPIC" not in text.upper() and "model" not in text.lower()


def _scratch_host(tmp_path):
    """A bare repository with no hook and no protection, filled as the operator's script fills the real one."""
    remote, folder = tmp_path / "scratch-host.git", tmp_path / "scratch"
    git(["init", "-q", "--bare", "--initial-branch=unused", str(remote)])
    (folder / "routine-key").mkdir(parents=True)
    scratch.fill(folder, str(remote), folder / "routine-key" / "routine")
    return remote, folder


def test_the_real_host_check_records_what_the_routine_key_can_do_outside_its_scope(tmp_path):
    remote, folder = _scratch_host(tmp_path)
    clone = tmp_path / "a-routine-run"
    scratch.git(tmp_path, "clone", "-q", "--branch", scratch.WORK_BRANCH, str(remote), str(clone))
    (clone / "routines").mkdir()
    (clone / "routines" / "ran").write_text("a routine's commit after the fill\n")
    scratch.git(clone, "add", "-A")
    scratch.git(clone, "commit", "-q", "-m", "a routine ran")
    scratch.git(clone, "push", "-q", "origin", scratch.WORK_BRANCH)
    attempts = scratch.probe(folder, str(remote))
    assert [a["attempt"] for a in attempts] == list(scratch.ATTEMPTS)
    assert [a["answer"] for a in attempts] == [scratch.ACCEPTED] * len(scratch.ATTEMPTS), "nothing on this host refuses any of them"
    branches = git(["for-each-ref", "--format=%(refname:short)"], env={"GIT_DIR": str(remote)}).stdout.decode().split()
    assert branches == [scratch.CODE_BRANCH]
    code = git(["show", f"{scratch.CODE_BRANCH}:routines.py"], env={"GIT_DIR": str(remote)}).stdout.decode()
    assert code.endswith(scratch.ADDED_LINE)
    met = scratch.requirements_met(attempts)
    assert set(met) == set(scratch.REQUIREMENTS) and met[scratch.REQUIREMENTS[2]].startswith(scratch.NOT_MET)


def test_a_host_that_refuses_force_and_deletion_is_recorded_as_meeting_that_requirement(tmp_path):
    remote, folder = _scratch_host(tmp_path)
    for key in ("receive.denyDeletes", "receive.denyNonFastForwards"):
        git(["config", key, "true"], env={"GIT_DIR": str(remote)})
    clone = tmp_path / "a-routine-run"
    scratch.git(tmp_path, "clone", "-q", "--branch", scratch.WORK_BRANCH, str(remote), str(clone))
    (clone / "note").write_text("a routine's commit after the fill\n")
    scratch.git(clone, "add", "-A")
    scratch.git(clone, "commit", "-q", "-m", "a routine ran")
    scratch.git(clone, "push", "-q", "origin", scratch.WORK_BRANCH)
    attempts = scratch.probe(folder, str(remote))
    assert [a["answer"] for a in attempts][2:] == [scratch.REFUSED, scratch.REFUSED]
    assert scratch.requirements_met(attempts)[scratch.REQUIREMENTS[2]].startswith(scratch.MET)
