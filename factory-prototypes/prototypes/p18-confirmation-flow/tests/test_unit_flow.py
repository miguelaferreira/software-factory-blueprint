"""The flow around the verifier, host-only: the confirm command and its ledger entries, one signing at a time, the
two-person rule when two operators exist, the emergency bypass and its post-hoc record, revocation, the health
findings, the walk's cache and clock, and the key-loss procedure as a dry run."""

import json
import time
from pathlib import Path

import pytest

from attacks import shorter_expiry, stricter, weaker
from presence_keys import USER_PRESENT, TestKey, TestPresenceKey
from teststate import ALICE, BOB, STAND_IN_RUNTIME, TestFactoryState, key_entry, operator, operators_json, stand_in_replay

from adapters.presence.fido2.adapter import Fido2Key
from adapters.presence.interface import PresenceUnavailable
from adapters.presence.secure_enclave import adapter as enclave
from factory import events as ev
from factory.ledger import Ledger
from p18 import (apply as ap, canonical, codes, differ, health, m1, policy, posthoc, release, request as rq, rollback as rb, seed, sign,
                 state as st, verifier)
from p18.active import StateStore
from p18.confirm import ASK_COUNT, EMERGENCY_WORD, ONE_TOUCH, confirm
from p18.gitread import Repo

pytestmark = pytest.mark.unit
YES, NO = "y", "n"
ONE_WEAKENING = "1"  # what an operator types for a request that lists one weakening (0080 point 6)
REVOKED_REASON = "predates the fix for a hole in G0"


@pytest.fixture
def ledger(tmp_path):
    return Ledger(tmp_path / "ledger.jsonl")


@pytest.fixture
def factory(lab, ledger):
    return lab.state(ledger=ledger)


@pytest.fixture
def pair(lab, ledger):
    return lab.state(ALICE, BOB, ledger=ledger)


def kinds(ledger, request: str = "") -> list[str]:
    return [e["kind"] for e in ledger.events(source=ev.SOURCE_CONFIRMATION) if not request or e["data"].get("request") == request]


# -- confirm: one request, one prompt, one signature, all of it in the ledger (0068) -------------------------------------------

def test_confirm_shows_the_request_asks_once_and_asks_the_key_once(factory, ledger, tmp_path):
    request = ap.propose_release(factory.flow, stricter(factory.tree()))
    key, said, asked = TestPresenceKey(factory.keys[ALICE]), [], []
    result = confirm(factory.flow, key, ALICE, request, tmp_path, ask=lambda q: asked.append(q) or YES, say=said.append)
    code = canonical.short_code(request)
    assert result["signed"] and result["ready"] and key.asked == 1 and len(asked) == 1 and code in asked[0]
    assert said[0].startswith(f"RED ZONE REQUEST {code}") and ONE_TOUCH in said and code in said[-1]
    assert kinds(ledger, request) == [ev.KIND_REQUEST_BUILT, ev.KIND_REQUEST_OPENED, ev.KIND_CONFIRMATION_REQUESTED,
                                      ev.KIND_CONFIRMATION_SIGNED, ev.KIND_CONFIRMATION_RECORDED]
    assert ap.apply(factory.flow, request).control.active["justified_by"]["id"] == request


def test_a_no_asks_the_key_for_nothing(factory, ledger, tmp_path):
    request = ap.propose_release(factory.flow, stricter(factory.tree()))
    key = TestPresenceKey(factory.keys[ALICE])
    assert not confirm(factory.flow, key, ALICE, request, tmp_path, ask=lambda q: NO, say=lambda t: None)["signed"]
    assert key.asked == 0 and ev.KIND_CONFIRMATION_REQUESTED not in kinds(ledger, request)


def test_a_weakening_is_signed_by_typing_how_many_it_lists_and_the_prompt_does_not_say(factory, tmp_path):
    """0080 point 6: neither `y` nor the code signs a weakening, and the prompt prints neither the code nor the count."""
    request = ap.propose_release(factory.flow, weaker(factory.tree()), evidence=stand_in_replay)
    key = TestPresenceKey(factory.keys[ALICE])
    code, asked = canonical.short_code(request), []
    count = str(len([e for e in ap.load(factory.flow, request)["core"]["diff"] if e["direction"] == differ.WEAKER]))
    for wrong in (YES, code, code.lower(), str(int(count) + 1)):
        assert not confirm(factory.flow, key, ALICE, request, tmp_path, ask=lambda q: asked.append(q) or wrong, say=lambda t: None)["signed"]
    assert key.asked == 0 and set(asked) == {ASK_COUNT} and code not in ASK_COUNT and count not in ASK_COUNT
    assert confirm(factory.flow, key, ALICE, request, tmp_path, ask=lambda q: count, say=lambda t: None)["signed"]


def test_an_emergency_that_weakens_nothing_is_signed_by_a_word_not_y(factory, tmp_path):
    request = ap.propose_release(factory.flow, stricter(factory.tree()), mode=rq.MODE_EMERGENCY)
    key = TestPresenceKey(factory.keys[ALICE])
    assert not confirm(factory.flow, key, ALICE, request, tmp_path, ask=lambda q: YES, say=lambda t: None)["signed"]
    assert confirm(factory.flow, key, ALICE, request, tmp_path, ask=lambda q: EMERGENCY_WORD, say=lambda t: None)["signed"]


def test_a_key_that_signs_without_presence_is_refused_before_anything_is_committed(factory, ledger, tmp_path):
    request = ap.propose_release(factory.flow, stricter(factory.tree()))
    tip = factory.repository.tip()
    with pytest.raises(verifier.Refused) as refused:
        confirm(factory.flow, TestPresenceKey(factory.keys[ALICE], flags=0), ALICE, request, tmp_path, ask=lambda q: YES, say=lambda t: None)
    assert refused.value.code == codes.NO_USER_PRESENCE and factory.repository.tip() == tip
    assert kinds(ledger, request)[-1] == ev.KIND_CONFIRMATION_FAILED


def test_a_key_that_does_not_answer_leaves_a_failed_entry(factory, ledger, tmp_path):
    class Silent(TestPresenceKey):
        def sign(self, message, namespace):
            raise PresenceUnavailable("no touch")
    request = ap.propose_release(factory.flow, stricter(factory.tree()))
    with pytest.raises(PresenceUnavailable):
        sign.sign_request(factory.flow, Silent(factory.keys[ALICE]), ALICE, request, tmp_path)
    assert kinds(ledger, request)[-2:] == [ev.KIND_CONFIRMATION_REQUESTED, ev.KIND_CONFIRMATION_FAILED]


def test_only_one_signing_at_a_time(factory, tmp_path):
    request = ap.propose_release(factory.flow, stricter(factory.tree()))
    with sign.one_at_a_time(tmp_path):
        with pytest.raises(sign.SigningBusy):
            sign.sign_request(factory.flow, TestPresenceKey(factory.keys[ALICE]), ALICE, request, tmp_path)
    assert sign.sign_request(factory.flow, TestPresenceKey(factory.keys[ALICE]), ALICE, request, tmp_path)["flags"] & USER_PRESENT


def test_only_one_request_of_a_kind_is_open(factory):
    first = ap.propose_release(factory.flow, stricter(factory.tree()))
    with pytest.raises(Exception, match=codes.ANOTHER_REQUEST_OPEN):
        ap.propose_release(factory.flow, stricter(stricter(factory.tree())))
    ap.reject(factory.flow, first)
    assert ap.propose_release(factory.flow, stricter(stricter(factory.tree()))) != first


# -- the two-person rule (0071 point 3) ---------------------------------------------------------------------------------------

def test_a_weakening_needs_two_operators_when_two_are_listed_and_says_so(pair):
    request = ap.propose_release(pair.flow, weaker(pair.tree()), evidence=stand_in_replay)
    core = ap.load(pair.flow, request)["core"]
    assert core["required_signatures"] == 2 and core["signature_rule"] == "two signatures from two operators: weakening"
    pair.confirm(request, ALICE)
    with pytest.raises(verifier.Refused, match=codes.NOT_ENOUGH_SIGNATURES):
        ap.apply(pair.flow, request)
    pair.confirm(request, BOB)
    assert ap.apply(pair.flow, request).history.applied[request]["operators"] == [ALICE, BOB]


def test_a_strengthening_needs_one_even_with_two_operators(pair):
    request = ap.propose_release(pair.flow, stricter(pair.tree()))
    assert ap.load(pair.flow, request)["core"]["required_signatures"] == 1
    pair.confirm(request, BOB)
    assert ap.apply(pair.flow, request).control.release == ap.load(pair.flow, request)["core"]["change"]


def test_a_list_change_needs_two_with_two_operators_and_one_with_one(pair, factory):
    for state, wanted, words in ((pair, 2, "two signatures from two operators: red-zone-list"),
                                 (factory, 1, f"{policy.RULE_NOT_APPLIED} (red-zone-list): 1 operator on the list")):
        request = ap.propose_change(state.flow, rq.KIND_RED_ZONES, shorter_expiry(state))
        core = ap.load(state.flow, request)["core"]
        assert (core["required_signatures"], core["signature_rule"]) == (wanted, words)
        assert state.confirm_and_apply(request).control.red_zones.expiry_days == 6


def test_an_operator_is_added_by_a_confirmed_list_change_and_can_then_sign(factory, tmp_path):
    carol = TestKey.generate(tmp_path, "carol")
    listed = json.loads(factory.flow.state().control.operators_bytes)["operators"] + [operator("carol", [key_entry(carol)])]
    request = ap.propose_change(factory.flow, rq.KIND_OPERATORS, operators_json(listed))
    loaded = ap.load(factory.flow, request)
    assert loaded["core"]["weakening"] and carol.fingerprint in rq.render(loaded).split("Other changes")[0], "a new key is shown first"
    factory.confirm_and_apply(request)
    factory.keys["carol"] = carol
    after = ap.propose_release(factory.flow, stricter(factory.tree()))
    factory.confirm(after, "carol")
    assert ap.apply(factory.flow, after).history.applied[after]["operators"] == ["carol"]


# -- the emergency bypass (0071 point 7) ----------------------------------------------------------------------------------------

def test_an_emergency_skips_the_replay_keeps_both_signatures_is_recorded_and_stays_open_until_the_posthoc_run(pair, ledger, tmp_path):
    request = ap.propose_release(pair.flow, weaker(pair.tree()), mode=rq.MODE_EMERGENCY)
    loaded = ap.load(pair.flow, request)
    assert loaded["core"]["required_signatures"] == 2 and not loaded["evidence"]["replay"]  # 0079: the replay is all it skips
    assert loaded["core"]["signature_rule"].startswith(rq.EMERGENCY_RULE)
    assert rq.render(loaded).splitlines()[1] == rq.EMERGENCY_BANNER
    with pytest.raises(verifier.Refused, match=codes.NOT_ENOUGH_SIGNATURES):
        ap.apply(pair.flow, request)
    with pytest.raises(verifier.Refused, match=codes.NO_USER_PRESENCE):
        pair.confirm(request, ALICE, flags=0)
    pair.confirm(request, ALICE)
    with pytest.raises(verifier.Refused, match=codes.NOT_ENOUGH_SIGNATURES):
        ap.apply(pair.flow, request)
    assert pair.flow.state().control.release != loaded["core"]["change"], "a request waits for the second operator with nothing changed"
    pair.confirm(request, BOB)
    ap.apply(pair.flow, request)
    assert [e["data"]["request"] for e in ledger.events(kind=ev.KIND_EMERGENCY_BYPASS)] == [request]
    assert ev.FINDING_EMERGENCY_OPEN in {f["finding"] for f in health.findings(pair.flow.state(), ledger.events(), pair.now())}
    ran = posthoc.run(pair.flow, request, [STAND_IN_RUNTIME], tmp_path,
                      replay_fn=lambda tree, runtime, cache, ledger: stand_in_replay({"gate_set": loaded["core"]["gate_set"]})["replay"][runtime],
                      suite_fn=lambda tree: {"result": "passed", "passed": 1, "failed": 0, "gate_set": loaded["core"]["gate_set"]})
    assert ran["suite"]["result"] == "passed" and request in pair.flow.state().history.posthoc
    assert ev.FINDING_EMERGENCY_OPEN not in {f["finding"] for f in health.findings(pair.flow.state(), ledger.events(), pair.now())}


def test_a_normal_signature_does_not_confirm_the_emergency_request_for_the_same_change(factory):
    normal = ap.propose_release(factory.flow, weaker(factory.tree()), evidence=stand_in_replay)
    signature = factory.sign(normal, ALICE)
    ap.reject(factory.flow, normal)
    emergency = ap.propose_release(factory.flow, weaker(factory.tree()), mode=rq.MODE_EMERGENCY)
    assert emergency != normal
    with pytest.raises(verifier.Refused, match=codes.SIGNATURE_DOES_NOT_VERIFY):
        ap.record_confirmation(factory.flow, emergency, ALICE, signature)


# -- revocation (0070 point 5) ---------------------------------------------------------------------------------------------------

def test_a_revocation_is_a_strengthening_request_with_one_signature(pair, ledger):
    first = pair.flow.state().control.release
    pair.confirm_and_apply(ap.propose_release(pair.flow, stricter(pair.tree())))
    request = ap.propose_change(pair.flow, rq.KIND_REVOCATION, ap.revocation(first, REVOKED_REASON))
    core = ap.load(pair.flow, request)["core"]
    assert (core["kind"], core["weakening"], core["required_signatures"], core["revokes"]) == (rq.KIND_REVOCATION, False, 1, [first])
    pair.confirm(request, BOB)
    assert first in ap.apply(pair.flow, request).control.revocations
    signal = rb.report_regression(ledger, "monitor", pair.flow.state().control.release, "gate-escape-rate", 1, 5)
    with pytest.raises(rb.RollbackRefused, match=codes.ROLLBACK_NO_VALID_TARGET):
        rb.rollback(pair.flow, ledger, signal["seq"])
    assert ledger.events(kind=ev.KIND_ROLLBACK_REFUSED)


def test_the_active_release_cannot_be_revoked_and_an_unknown_one_neither(factory):
    for target, code in ((factory.flow.state().control.release, codes.REVOCATION_OF_THE_ACTIVE_RELEASE), ("f" * 64, codes.REVOCATION_TARGET_UNKNOWN)):
        with pytest.raises(rq.RequestError) as refused:
            ap.propose_change(factory.flow, rq.KIND_REVOCATION, ap.revocation(target, REVOKED_REASON))
        assert refused.value.code == code


def test_a_release_can_revoke_the_ones_before_it(factory, ledger):
    first = factory.flow.state().control.release
    tree = stricter(factory.tree()) | {release.REVOKES: (json.dumps([first]) + "\n").encode()}
    request = ap.propose_release(factory.flow, tree, "fixes a hole; do not go back")
    loaded = ap.load(factory.flow, request)
    assert loaded["core"]["revokes"] == [first] and not loaded["core"]["weakening"] and first[:16] in rq.render(loaded)
    assert first in factory.confirm_and_apply(request).control.revocations
    assert [e["data"]["release"] for e in ledger.events(kind=ev.KIND_RELEASE_REVOKED)] == [first]


def test_a_rollback_does_not_reach_past_a_revoked_release(factory, ledger):
    """0077: when the release before this one is revoked there is no target. 0070 point 4's older release is gone."""
    second = factory.confirm_and_apply(ap.propose_release(factory.flow, stricter(factory.tree()))).control.release
    third = factory.confirm_and_apply(ap.propose_release(factory.flow, stricter(factory.tree()))).control.release
    factory.confirm_and_apply(ap.propose_change(factory.flow, rq.KIND_REVOCATION, ap.revocation(second, REVOKED_REASON)))
    signal = rb.report_regression(ledger, "monitor", third, "gate-escape-rate", 1, 5)
    with pytest.raises(rb.RollbackRefused, match=codes.ROLLBACK_NO_VALID_TARGET):
        rb.rollback(factory.flow, ledger, signal["seq"])
    assert factory.flow.state().control.release == third


def test_one_rollback_then_none_until_a_request_is_applied(factory, ledger):
    """0077 points 1 and 2: one step back; then nothing automatic until the operator confirms a release again."""
    first = factory.flow.state().control.release
    second = factory.confirm_and_apply(ap.propose_release(factory.flow, stricter(factory.tree()))).control.release

    def signal() -> int:
        return rb.report_regression(ledger, "monitor", factory.flow.state().control.release, "gate-escape-rate", 1, 5)["seq"]
    assert rb.rollback(factory.flow, ledger, signal()).control.release == first
    with pytest.raises(rb.RollbackRefused, match=codes.ROLLBACK_AFTER_A_ROLLBACK):
        rb.rollback(factory.flow, ledger, signal())
    third = factory.confirm_and_apply(ap.propose_release(factory.flow, stricter(stricter(factory.tree())))).control.release
    assert third not in (first, second)
    assert rb.rollback(factory.flow, ledger, signal()).control.release == first


# -- health findings (0071 point 5, 0068 point 3) ----------------------------------------------------------------------------------

def test_fast_confirmations_raise_a_finding_and_block_nothing(factory, ledger, tmp_path):
    key = TestPresenceKey(factory.keys[ALICE])
    for _ in range(3):
        request = ap.propose_release(factory.flow, stricter(factory.tree()))
        confirm(factory.flow, key, ALICE, request, tmp_path, ask=lambda q: YES, say=lambda t: None)
        ap.apply(factory.flow, request)
    found = health.report(factory.flow, factory.now())
    assert [f["finding"] for f in found] == [ev.FINDING_RUBBER_STAMP] and len(found[0]["requests"]) == 3
    assert [e["data"]["finding"] for e in ledger.events(kind=ev.KIND_HEALTH_FINDING)] == [ev.FINDING_RUBBER_STAMP]
    fast_s = factory.flow.state().control.red_zones.rubber_stamp["fast_s"]
    assert all(d["from"] == "opened" and d["dwell_s"] < fast_s for d in health.dwell_times(factory.flow.state(), ledger.events()))


def test_a_weakening_signed_within_seconds_raises_the_finding_on_its_own(factory, ledger, tmp_path):
    request = ap.propose_release(factory.flow, weaker(factory.tree()), evidence=stand_in_replay)
    confirm(factory.flow, TestPresenceKey(factory.keys[ALICE]), ALICE, request, tmp_path, ask=lambda q: ONE_WEAKENING, say=lambda t: None)
    found = health.findings(factory.flow.state(), ledger.events(), factory.now())
    assert [f["finding"] for f in found] == [ev.FINDING_RUBBER_STAMP] and "weakening" in found[0]["detail"]


def test_a_confirmation_the_tool_did_not_ask_for_is_a_finding(factory, ledger, tmp_path):
    request = ap.propose_release(factory.flow, stricter(factory.tree()))
    factory.confirm(request, ALICE)  # a signature that reaches the state without `confirm` having asked a key for it
    found = [f for f in health.findings(factory.flow.state(), ledger.events(), factory.now()) if f["finding"] == ev.FINDING_UNREQUESTED_SIGNATURE]
    assert found and found[0]["requests"] == [request]


def test_a_counter_that_skips_is_a_finding(factory, ledger, tmp_path):
    key = TestPresenceKey(factory.keys[ALICE])
    first = ap.propose_release(factory.flow, stricter(factory.tree()))
    confirm(factory.flow, key, ALICE, first, tmp_path, ask=lambda q: YES, say=lambda t: None)
    ap.apply(factory.flow, first)
    factory.keys[ALICE].sign(b"something this tool never asked for")  # the key signs once outside the flow
    second = ap.propose_release(factory.flow, stricter(factory.tree()))
    confirm(factory.flow, key, ALICE, second, tmp_path, ask=lambda q: YES, say=lambda t: None)
    details = [f["detail"] for f in health.findings(factory.flow.state(), ledger.events(), factory.now()) if f["finding"] == ev.FINDING_UNREQUESTED_SIGNATURE]
    assert any("between counters 1 and 3" in d for d in details), details


def test_more_requests_than_the_weekly_budget_is_a_finding(factory, ledger):
    for _ in range(6):
        ap.reject(factory.flow, ap.propose_release(factory.flow, stricter(factory.tree())))
    assert ev.FINDING_VOLUME in {f["finding"] for f in health.findings(factory.flow.state(), ledger.events(), factory.now())}


# -- the walk: seed, cache and clock (0064 points 3 and 4) -----------------------------------------------------------------------

def walk(factory, **kw) -> st.State:
    return st.walk(Repo(Path(factory.pin.repository)), factory.pin.seed, Path(factory.pin.signers), **kw)


def test_a_reader_with_another_seed_gets_no_state(factory, lab):
    other = lab.state()
    with pytest.raises(st.StateInvalid) as refused:
        st.walk(Repo(Path(factory.pin.repository)), other.pin.seed, Path(factory.pin.signers))
    assert refused.value.code == codes.STATE_NOT_FOUND
    assert StateStore(factory.pin.__class__(factory.pin.repository, other.pin.seed, factory.pin.signers)).problem("0" * 64).startswith("the factory state does not verify")


def test_the_cache_changes_the_time_and_not_the_answer(factory, tmp_path):
    factory.confirm_and_apply(ap.propose_release(factory.flow, stricter(factory.tree())))
    cold = walk(factory)
    first = walk(factory, cache=tmp_path / "cache.json")
    again = walk(factory, cache=tmp_path / "cache.json")
    for found in (first, again):
        assert (found.tip, found.control.base, found.history.applied, found.history.counters) == \
            (cold.tip, cold.control.base, cold.history.applied, cold.history.counters)
    (tmp_path / "cache.json").write_text("not json")
    assert walk(factory, cache=tmp_path / "cache.json").control.base == cold.control.base


def test_a_cache_made_under_another_seed_or_key_is_not_used(factory, lab, tmp_path):
    other = lab.state()
    other.confirm_and_apply(ap.propose_release(other.flow, stricter(other.tree())))
    walk(other, cache=tmp_path / "cache.json")
    assert walk(factory, cache=tmp_path / "cache.json").tip == factory.repository.tip()


OTHER_VERIFIER, A_REQUEST_NOBODY_MADE = "another verifier's code", "f" * 64


def test_a_cache_made_by_another_verifier_is_not_used(factory, tmp_path, monkeypatch):
    """Found on the real state after review round 1: its cached walk answered while a walk from the seed refused it. A
    cache holds the verdicts of the code that wrote it, so a reader with other code starts at the seed."""
    factory.confirm_and_apply(ap.propose_release(factory.flow, stricter(factory.tree())))
    cache = tmp_path / "cache.json"
    cold = walk(factory)
    walk(factory, cache=cache)
    stored = json.loads(cache.read_text())
    stored["history"]["rejected"].append(A_REQUEST_NOBODY_MADE)
    cache.write_text(json.dumps(stored))
    assert A_REQUEST_NOBODY_MADE in walk(factory, cache=cache).history.rejected, "what a cache holds is taken: consistency (0064 point 4)"
    monkeypatch.setattr(st, "code_version", lambda: OTHER_VERIFIER)
    assert walk(factory, cache=cache).history.rejected == cold.history.rejected


def test_the_hosts_clock_judges_new_commits_and_expiry(factory):
    request = ap.propose_release(factory.flow, stricter(factory.tree()))
    factory.confirm(request, ALICE)
    tip, now = factory.repository.tip(), factory.now()
    assert walk(factory, now=now, new_after=factory.pin.seed).tip == tip
    with pytest.raises(st.StateInvalid) as refused:
        walk(factory, now=now + 2 * st.CLOCK_SKEW_S, new_after=factory.pin.seed)
    assert refused.value.code == codes.COMMIT_TIME_NOT_NOW
    state = factory.flow.state()
    with pytest.raises(verifier.Refused) as late:
        verifier.verify(state.repo, state.tip, state.control, state.history, request, now + 8 * rq.DAY_S)
    assert late.value.code == codes.REQUEST_EXPIRED


# -- key loss, one operator: the offline procedure as a dry run (0065 point 7) ------------------------------------------------------

def test_losing_one_of_two_keys_is_an_ordinary_list_change_signed_with_the_other(lab, tmp_path):
    first, spare = TestKey.generate(tmp_path, "enclave"), TestKey.generate(tmp_path, "spare")
    factory = lab.state(ALICE, operators_bytes=operators_json([operator(ALICE, [key_entry(first), key_entry(spare)])]), keys={ALICE: spare})
    listed = json.loads(factory.flow.state().control.operators_bytes)["operators"]
    listed[0]["keys"][0]["status"] = "lost"
    request = ap.propose_change(factory.flow, rq.KIND_OPERATORS, operators_json(listed))
    assert not ap.load(factory.flow, request)["core"]["weakening"], "retiring a key is a strengthening"
    factory.confirm_and_apply(request)
    later = ap.propose_release(factory.flow, stricter(factory.tree()))
    with pytest.raises(verifier.Refused, match=codes.KEY_NOT_LISTED):
        factory.confirm(later, ALICE, key=first)
    factory.confirm(later, ALICE)


def test_with_every_key_lost_a_new_seed_carries_the_release_over_and_old_pins_refuse_it(lab, tmp_path):
    """host/operator-key-loss.md, steps 2 to 5, against a test state repository."""
    old = lab.state()
    old.confirm_and_apply(ap.propose_release(old.flow, stricter(old.tree())))
    before = old.flow.state()
    new_key = TestKey.generate(tmp_path, "replacement")
    listed = operators_json([operator(ALICE, [key_entry(new_key)])])
    files = seed.seed_files(old.tree(), listed, before.control.red_zones_bytes, supersedes=before.tip, note="every key lost on 2026-12-18")
    from adapters.state.local_bare.adapter import LocalBareState
    repository = LocalBareState(tmp_path / "new-state.git").init()
    new_seed = repository.seed(files, "Seed after key loss")
    pin = repository.protect(new_seed, old.writer.allowed_signers)
    renewed = TestFactoryState(tmp_path, repository, old.writer, ap.Flow(repository, old.writer, StateStore(pin)), pin, {ALICE: new_key})
    after = renewed.flow.state()
    assert (after.control.release, after.gate_set) == (before.control.release, before.gate_set), "the release in force is carried over"
    assert json.loads(after.repo.blob(after.repo.tree(after.tip)[seed.SEED_FILE]))["supersedes"] == before.tip
    with pytest.raises(st.StateInvalid):  # a reader still pinned to the old seed gets no state from the new repository
        st.walk(Repo(Path(pin.repository)), old.pin.seed, Path(pin.signers))
    request = ap.propose_release(renewed.flow, stricter(renewed.tree()))
    with pytest.raises(verifier.Refused, match=codes.KEY_NOT_LISTED):
        renewed.confirm(request, ALICE, key=old.keys[ALICE])
    renewed.confirm(request, ALICE)
    assert ap.apply(renewed.flow, request).control.active["sequence"] == 1


# -- the seed script and a Secure Enclave key as M1 found it (0073) ----------------------------------------------------------------

HANDLE, SEED_OPERATOR, SEED_NAME, SEED_DATE, SEED_STATE = "handle", "miguel", "Miguel", "2026-12-18", "state"
ENCLAVE_LABEL = "factory-confirmation"
RESIDENT_KEY_BIT = 0x20  # OpenSSH's SSH_SK_RESIDENT_KEY; Apple's provider returns it in every signature's flags (M1)
ENCLAVE_FLAGS, ENCLAVE_COUNTER = USER_PRESENT | RESIDENT_KEY_BIT, 1  # what all 22 signatures of M1 carried
DRY_RUN_NOTE = "dry run: nothing written"
OTHER_FINGERPRINT = "SHA256:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
PROBE_KEY, M1_RECORD_TIME, M1_SIGNATURES = "probe", "20261218T202611Z", 2


def enrolment_line(fingerprint: str, protection: str) -> str:
    """One line of `sc_auth list-ctk-identities -t ssh`, as the key script saves it."""
    return f"p-256-ne {fingerprint} {protection}  {ENCLAVE_LABEL} {ENCLAVE_LABEL}               18/12/2027, 21:20 YES\n"


def enclave_handle(tmp_path, line=None) -> tuple[TestKey, Path]:
    """A handle with its public key file and, if `line(fingerprint)` gives one, its enrolment line."""
    key, handle = TestKey.generate(tmp_path, HANDLE), tmp_path / HANDLE
    Path(f"{handle}.pub").write_text(key.public_key + " comment\n")
    if line is not None:
        Path(f"{handle}{enclave.ENROLMENT_SUFFIX}").write_text(line(key.fingerprint))
    return key, handle


def seed_arguments(tmp_path, handle: Path) -> list[str]:
    return ["--state-dir", str(tmp_path / SEED_STATE), "--operator", SEED_OPERATOR, "--name", SEED_NAME, "--key", str(handle),
            "--enrolled", SEED_DATE]


def test_the_seed_script_writes_nothing_without_commit(tmp_path, capsys):
    key, handle = enclave_handle(tmp_path, lambda fingerprint: enrolment_line(fingerprint, enclave.PROTECTION_BIO))
    assert seed.main(seed_arguments(tmp_path, handle)) == 0
    printed = capsys.readouterr().out
    assert key.fingerprint in printed and DRY_RUN_NOTE in printed and not (tmp_path / SEED_STATE).exists()
    assert enrolment_line(key.fingerprint, enclave.PROTECTION_BIO).strip() in printed, "the operator sees what protects the key"


@pytest.mark.parametrize("line", [
    None,
    lambda fingerprint: enrolment_line(fingerprint, enclave.PROTECTION_NONE),
    lambda fingerprint: enrolment_line(OTHER_FINGERPRINT, enclave.PROTECTION_BIO),
    lambda fingerprint: "",
], ids=["no-enrolment-line", "a-key-made-without-protection", "another-keys-line", "an-empty-line"])
def test_the_seed_script_refuses_a_secure_enclave_key_without_its_bio_enrolment_line(tmp_path, line):
    _key, handle = enclave_handle(tmp_path, line)
    with pytest.raises(SystemExit) as refused:
        seed.main(seed_arguments(tmp_path, handle))
    assert refused.value.code == seed.NO_ENROLMENT and not (tmp_path / SEED_STATE).exists()


def test_a_secure_enclave_key_is_listed_on_the_presence_flag_and_a_fido2_key_on_verification():
    assert enclave.SecureEnclaveKey.name == seed.PROVIDER_SECURE_ENCLAVE and Fido2Key.name == seed.PROVIDER_FIDO2
    assert enclave.SecureEnclaveKey.user_verification is False, "M1: its signatures never carry the user-verification flag"
    assert seed.USER_VERIFICATION[seed.PROVIDER_SECURE_ENCLAVE] is False and seed.USER_VERIFICATION[seed.PROVIDER_FIDO2] is True


def test_a_key_listed_like_a_secure_enclave_key_confirms_with_the_flags_and_the_counter_m1_read(lab, tmp_path):
    key = TestKey.generate(tmp_path, HANDLE)
    entry = key_entry(key, user_verification=seed.USER_VERIFICATION[seed.PROVIDER_SECURE_ENCLAVE], counter=policy.COUNTER_NONE)
    state = lab.state(ALICE, operators_bytes=operators_json([operator(ALICE, [entry])]), keys={ALICE: key})
    for sequence in (1, 2):  # the counter never moves, and the second confirmation is still accepted
        request = ap.propose_release(state.flow, stricter(state.tree()))
        state.confirm(request, ALICE, flags=ENCLAVE_FLAGS, counter=ENCLAVE_COUNTER)
        assert ap.apply(state.flow, request).control.active["sequence"] == sequence


def test_the_same_signature_is_refused_for_a_key_listed_with_verification(factory):
    request = ap.propose_release(factory.flow, stricter(factory.tree()))
    with pytest.raises(verifier.Refused, match=codes.NO_USER_VERIFICATION):
        factory.confirm(request, ALICE, flags=ENCLAVE_FLAGS, counter=ENCLAVE_COUNTER)


def test_the_unprotected_probe_compares_its_flags_with_the_protected_keys_m1_record(tmp_path, monkeypatch):
    monkeypatch.setattr(m1.records, "MEASUREMENTS", tmp_path)
    key = TestPresenceKey(TestKey.generate(tmp_path, PROBE_KEY), flags=ENCLAVE_FLAGS)
    assert m1.unprotected_probe(key, dry=True)["protected_key"] == {}, "no M1 record: nothing to compare with"
    signatures = [{"signed": True, "flags": f"0x{ENCLAVE_FLAGS:02x}", "counter": ENCLAVE_COUNTER}] * M1_SIGNATURES
    record = tmp_path / f"{M1_RECORD_TIME}-{m1.RECORD}-{enclave.SecureEnclaveKey.name}.json"
    record.write_text(json.dumps({"metrics": {"M1": {"in_a_row": {"signatures": signatures}}}}))
    probe = m1.unprotected_probe(key, dry=True)
    assert probe["signed"] == m1.PROBE_SIGNATURES and probe["signs_without_a_touch"] and probe["same_flags_as_the_protected_key"]
    assert probe["protected_key"] == {"record": record.name, "flags": [f"0x{ENCLAVE_FLAGS:02x}"], "counters": [ENCLAVE_COUNTER]}
    different = m1.unprotected_probe(TestPresenceKey(TestKey.generate(tmp_path, HANDLE), flags=USER_PRESENT), dry=True)
    assert not different["same_flags_as_the_protected_key"], "a probe whose flags differ says so"
