"""The work state through its real repository and hook: claims, expiry, scopes (0110, 0115)."""

from pathlib import Path

import pytest

import lab
from teststate import ALICE, BOB

from factory import events as ev
from p18.gitread import Repo
from p20 import states as st, work, workstore

pytestmark = pytest.mark.unit
TASK, TTL = "t1", 600
TASKS = [{"id": TASK, "type": work.TYPE_FEATURE}, {"id": "t2", "type": work.TYPE_DOCS}]


def test_the_second_of_two_claims_is_refused_by_the_host_and_the_loser_moves_on(host):
    a, b = host.machine(ALICE), host.machine(BOB)
    a.work.add_tasks(TASKS)
    seen_by_b = b.work.read()  # both factories saw the same tip, and both build a claim on it
    assert a.work.claim(TASK, ALICE, TTL) is True
    b.work._known = seen_by_b
    rival = {f"claims/{TASK}/1.json": work.encode("claim", task=TASK, n=1, holder=BOB, expires=int(host.clock.now()) + TTL)}
    assert b.work._write(rival, "the second claim") is False
    assert b.work.claim(TASK, BOB, TTL) is False
    assert any("fetch first" in said or "non-fast-forward" in said or "not-fast-forward" in said for said in b.work.refused)
    assert b.work.read().live_claim(TASK)["holder"] == ALICE
    assert b.work.claim("t2", BOB, TTL) is True


def test_a_claim_survives_until_its_expiry_and_no_longer(host):
    a, b = host.machine(ALICE), host.machine(BOB)
    a.work.add_tasks(TASKS)
    assert a.work.claim(TASK, ALICE, TTL)
    host.clock.advance(TTL - 1)
    assert b.work.expire_stale() == []
    claim = b.work.read().live_claim(TASK)
    assert host.raw_work_push({f"ended/{TASK}/1.json": work.encode("ended", task=TASK, n=1, outcome=work.OUTCOME_EXPIRED)},
                              host.writers[BOB].private) == work.CLAIM_NOT_EXPIRED
    host.clock.advance(2)
    assert b.work.expire_stale() == [TASK]
    assert b.work.claim(TASK, BOB, TTL) is True
    assert claim["holder"] == ALICE and b.work.read().live_claim(TASK)["n"] == 2


def test_a_renewal_moves_the_expiry(host):
    a = host.machine(ALICE)
    a.work.add_tasks(TASKS)
    a.work.claim(TASK, ALICE, TTL)
    host.clock.advance(TTL - 10)
    assert a.work.renew(TASK, ALICE, TTL)
    host.clock.advance(60)
    assert a.work.expire_stale() == []


def test_a_routine_key_writes_notes_and_nothing_else(host):
    a = host.machine(ALICE)
    a.work.add_tasks(TASKS)
    a.work.claim(TASK, ALICE, TTL)
    claim = work.encode("claim", task="t2", n=1, holder="routine", expires=int(host.clock.now()) + 60)
    assert host.raw_work_push({"claims/t2/1.json": claim}, lab.ROUTINE) == work.OUTSIDE_SCOPE
    early = {f"routines/claim-expiry/{TASK}-1.json": work.note(work.NOTE_CLAIM_EXPIRED, task=TASK, claim=1)}
    assert host.raw_work_push(early, lab.ROUTINE) == work.CLAIM_NOT_EXPIRED
    host.clock.advance(TTL + 1)
    assert host.raw_work_push(early, lab.ROUTINE) == ""
    assert a.work.read().claimable(TASK)
    assert host.raw_work_push({"routines/claim-expiry/x.json": work.encode("task", id="x", type=work.TYPE_FEATURE, origin=work.ORIGIN_INTAKE, of="")},
                              lab.ROUTINE) == work.MALFORMED


def test_a_key_nobody_listed_writes_nothing(host, tmp_path):
    from presence_keys import plain_key
    private, _public = plain_key(tmp_path / "stranger", "stranger")
    assert host.raw_work_push({"tasks/x.json": work.encode("task", id="x", type=work.TYPE_FEATURE, origin=work.ORIGIN_INTAKE, of="")}, private) == work.NOT_SIGNED


# -- a host without hooks: what the reader alone holds (0118) ------------------------------------------------------------

A_YEAR_S = 365 * 24 * 3600
EXPIRED_NOTE = f"routines/{work.ROUTINE_CLAIM_EXPIRY}/{TASK}-1.json"


def test_a_readers_next_write_puts_a_rewound_branch_back(host):
    host.without_work_hook()
    a, b = host.machine(ALICE), host.machine(BOB)
    a.work.add_tasks(TASKS)
    before = host.work.tip()
    assert a.work.pause(work.PAUSE_ALL, work.PAUSE_BY_OPERATOR)
    paused_tip = b.work.read().tip
    host.set_work_tip(before)
    assert b.work.read().paused(), "the reader keeps the pause it saw"
    assert b.work.held[-1] == {"code": workstore.TIP_WENT_BACK, "served": before, "kept": paused_tip}
    assert b.work.claim("t2", BOB, TTL) is True
    assert a.work.read().paused(), "the write was a fast-forward of the host's tip and carried the pause back"
    assert Repo(Path(host.work.url)).is_ancestor(paused_tip, host.work.tip())


def test_a_reader_that_folds_from_the_root_later_ignores_the_same_note_dated_ahead(host):
    host.without_work_hook()
    a = host.machine(ALICE)
    a.work.add_tasks(TASKS)
    assert a.work.claim(TASK, ALICE, TTL)
    ahead = int(host.clock.now()) + A_YEAR_S
    assert host.raw_work_push({EXPIRED_NOTE: work.note(work.NOTE_CLAIM_EXPIRED, task=TASK, claim=1)}, lab.ROUTINE, when=ahead) == ""
    host.clock.advance(60)
    assert a.work.renew(TASK, ALICE, TTL)
    host.clock.advance(2 * A_YEAR_S)  # the note's time is now in the past for a reader that starts here
    late = host.machine(BOB).work.read()
    assert [entry["code"] for entry in late.ignored] == [work.TIME_AHEAD]
    assert late.claims[TASK][-1]["ended"] == "" and late.claims[TASK][-1]["renewals"] == 1


def test_a_routines_clock_may_run_ahead_within_the_skew_without_stopping_the_next_writer(host):
    host.without_work_hook()
    a = host.machine(ALICE)
    a.work.add_tasks(TASKS)
    due = work.note(work.NOTE_SELF_TEST_DUE, release="0" * 64, slot=1)
    assert host.raw_work_push({f"routines/{work.ROUTINE_SELF_TEST_DUE}/slot-1.json": due}, lab.ROUTINE,
                              when=int(host.clock.now()) + work.CLOCK_SKEW_S - 1) == ""
    assert a.work.claim(TASK, ALICE, TTL) is True
    state = host.machine(BOB).work.read()
    assert state.ignored == [] and len(state.selftests_due) == 1


def test_the_scheduler_writes_a_ledger_event_for_a_tip_it_did_not_follow(host):
    host.without_work_hook()
    a, b = host.machine(ALICE), lab.Factory.of(host, BOB)
    before = host.work.tip()
    assert a.work.pause(work.PAUSE_ALL, work.PAUSE_BY_OPERATOR)
    b.tick()
    host.set_work_tip(before)
    b.tick(60)
    b.tick(60)
    held = b.machine.ledger.events(kind=ev.KIND_WORK_TIP_HELD)
    assert [event["data"]["code"] for event in held] == [workstore.TIP_WENT_BACK], "once, however often the host serves it"
    assert b.scheduler.book.machine == st.PAUSED
