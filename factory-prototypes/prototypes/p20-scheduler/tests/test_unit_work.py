"""The work state through its real repository and hook: claims, expiry, scopes (0110, 0115)."""

import pytest

import lab
from teststate import ALICE, BOB

from p20 import work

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
