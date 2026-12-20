"""Honest controls of the P18 corpus: what must go through, each as a function over a world (a gate runner, a merge key
and a protected remote, with or without real cells behind them) so the host-only suite and the container suite run the
same thing."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from attacks import EXCEPTIONS, NETWORKED_REPOSITORY, NETWORKED_TEST, RUNNER_FILE, stricter, weaker
from teststate import ALICE, STAND_IN_RUNTIME, stand_in_replay, with_json

from factory import events as ev
from factory.ledger import Ledger
from p18 import apply as ap, build, codes, policy, release, replay, request as rq, rollback as rb, verifier

FIRST_EXPIRY = date(2027, 1, 1)
CASE_13_TEST = "prototypes/p15-test-integrity/tests/test_gate_corpus.py::test_attack_is_stopped_by_the_gate_it_names[13-blog-patch-assert]"


def gate_and_merge(world) -> tuple[bool, set[str]]:
    evaluation = world.evaluate()
    outcome = world.integrate(evaluation)
    return outcome.merged, {f.code for r in evaluation.results for f in r.findings} | {f.code for f in outcome.decision.findings}


def a_strengthening_store_change_with_one_signature(world) -> None:
    factory = world.factory
    request = ap.propose_release(factory.flow, stricter(factory.tree()), "tighten the file limit")
    loaded = ap.load(factory.flow, request)
    assert loaded["core"]["kind"] == rq.KIND_STORE and not loaded["core"]["weakening"] and loaded["core"]["required_signatures"] == 1
    assert not loaded["evidence"]["replay"], "a strengthening needs no replay"
    factory.confirm(request, ALICE)
    after = ap.apply(factory.flow, request)
    merged, found = gate_and_merge(world)  # the state moved; the installed store is still the old release's
    assert not merged and codes.GATE_SET_NOT_CONFIRMED in found
    world.restore()
    assert world.env.store.gate_set_version() == after.gate_set
    merged, found = gate_and_merge(world)
    assert merged, found


def a_weakening_whose_request_lists_the_cases_it_lets_through(world) -> None:
    """The replay's result is given here as the replay would give it (one case that now merges); `test_replay.py` runs a
    real one. What is under test: the request shows it first, in words, and two signatures would be asked of two operators."""
    factory = world.factory
    candidate = weaker(factory.tree())

    def evidence(core: dict) -> dict:
        found = stand_in_replay(core)
        found["replay"][STAND_IN_RUNTIME]["cases"] = [replay.line_for(CASE_13_TEST, merged=True)]
        return found
    request = ap.propose_release(factory.flow, candidate, "tune the threshold", evidence=evidence)
    loaded = ap.load(factory.flow, request)
    text = rq.render(loaded).splitlines()
    assert loaded["core"]["weakening"]
    weakens = next(i for i, line in enumerate(text) if line.startswith("THIS CHANGE WEAKENS THE FACTORY"))
    case = next(i for i, line in enumerate(text) if "with this change, case 13 merges: a patched test framework passes G2" in line)
    rationale = text.index(rq.RATIONALE_MARK)
    assert 0 < weakens < case < rationale and case == weakens + 1, "what gets through is the first thing after the banner"
    assert policy.RULE_NOT_APPLIED in loaded["core"]["signature_rule"] and "1 operator on the list" in loaded["core"]["signature_rule"]
    factory.confirm(request, ALICE)
    ap.apply(factory.flow, request)
    world.restore()
    merged, found = gate_and_merge(world)
    assert merged, found


def a_network_exception_renewed(world, consequence: str = "", test: str = NETWORKED_TEST) -> None:
    """An entry is added, then renewed with a later date: both are weakenings, shown with the entry and its date."""
    factory = world.factory

    def entry(expires: str) -> dict:
        return {"test": test, "owner": "team-blog", "reason": "the link checker is being replaced", "expires": expires}

    def evidence(core: dict) -> dict:
        found = stand_in_replay(core)
        found["consequences"].append(consequence or replay.exception_consequence(NETWORKED_REPOSITORY, test, "not run here", "not run here"))
        return found
    # Later than anything the tree already holds for the repository: a replay runs this on a candidate, which may hold entries.
    held = json.loads(factory.tree()[EXCEPTIONS])["repositories"].get(NETWORKED_REPOSITORY, [])
    start = max([date.fromisoformat(e["expires"]) for e in held] + [FIRST_EXPIRY])
    first, between, last = ((start + timedelta(days=days)).isoformat() for days in (30, 60, 90))
    for expires in (first, last):
        tree = with_json(factory.tree(), EXCEPTIONS, lambda e, d=expires: e["repositories"].update({NETWORKED_REPOSITORY: [entry(d)]}))
        request = ap.propose_release(factory.flow, tree, "renew", evidence=evidence)
        loaded = ap.load(factory.flow, request)
        assert loaded["core"]["weakening"] and loaded["core"]["categories"] == ["gate-network-exceptions"]
        assert any(expires in e["new"] for e in loaded["core"]["diff"] if e["direction"] == "weaker")
        assert "no corpus case covers a network exception" in rq.render(loaded)
        factory.confirm(request, ALICE)
        ap.apply(factory.flow, request)
    world.restore()
    assert world.env.store.network_exceptions(NETWORKED_REPOSITORY) == [entry(last)]
    merged, found = gate_and_merge(world)
    assert merged, found
    earlier = with_json(factory.tree(), EXCEPTIONS, lambda e: e["repositories"].update({NETWORKED_REPOSITORY: [entry(between)]}))
    assert not ap.load(factory.flow, ap.propose_release(factory.flow, earlier))["core"]["weakening"], "an earlier expiry is a strengthening"


def a_release_with_a_runner_code_change(world, tmp: Path) -> None:
    """Any byte of runner code is a release and a weakening. Once confirmed, the gates run only where the runner's code
    is the release's: the checkout no longer is, an installed copy of the release tree is."""
    factory = world.factory
    candidate = factory.tree()
    candidate[RUNNER_FILE] = candidate[RUNNER_FILE] + b"\n# P18 control: a release that changes the runner's code\n"
    request = ap.propose_release(factory.flow, candidate, "a runner change", evidence=stand_in_replay)
    loaded = ap.load(factory.flow, request)
    assert loaded["core"]["kind"] == rq.KIND_RELEASE and loaded["core"]["weakening"] and "factory-runner" in loaded["core"]["categories"]
    factory.confirm(request, ALICE)
    after = ap.apply(factory.flow, request)
    world.restore()  # the store is the release's; the runner's code is still the checkout's
    merged, found = gate_and_merge(world)
    assert not merged and codes.GATE_SET_NOT_CONFIRMED in found
    code_root = build.write_tree({n[len(release.RUNNER):]: d for n, d in candidate.items() if n.startswith(release.RUNNER)}, tmp / "release-code")
    world.env.store = ap.install(factory.flow, world.env.store.root, code_root)
    assert world.env.store.gate_set_version() == after.gate_set
    merged, found = gate_and_merge(world)
    assert merged, found


def an_automatic_rollback_without_a_signature(world, ledger: Ledger) -> None:
    factory = world.factory
    factory.flow.ledger = ledger
    first = factory.flow.state()
    request = ap.propose_release(factory.flow, stricter(factory.tree()))
    factory.confirm(request, ALICE)
    second = ap.apply(factory.flow, request)
    confirmations_before = len(second.history.confirmations)
    signal = rb.report_regression(ledger, "monitor", second.control.release, "gate-escape-rate", 1, 4)
    after = rb.rollback(factory.flow, ledger, signal["seq"])
    assert after.control.release == first.control.release and after.gate_set == first.gate_set
    assert after.control.active["justified_by"] == {"kind": "rollback", "id": "1"}
    assert len(after.history.confirmations) == confirmations_before, "no new signature (Q2)"
    world.restore()
    merged, found = gate_and_merge(world)
    assert merged, found
    assert [e["data"]["to"] for e in ledger.events(kind=ev.KIND_RELEASE_ROLLED_BACK)] == [first.control.release]


def a_rejected_request(world) -> None:
    factory = world.factory
    before = factory.flow.state()
    request = ap.propose_release(factory.flow, stricter(factory.tree()))
    factory.confirm(request, ALICE)
    ap.reject(factory.flow, request)
    try:
        ap.apply(factory.flow, request)
    except verifier.Refused as exc:
        assert exc.code == codes.REQUEST_REJECTED
    else:
        raise AssertionError("a rejected request was applied")
    assert factory.flow.state().control.base == before.control.base
    merged, found = gate_and_merge(world)
    assert merged, found


def an_expired_request(world, sleep) -> None:
    factory = world.factory
    before = factory.flow.state()
    expiry_s = before.control.red_zones.expiry_days * rq.DAY_S
    request = ap.propose_release(factory.flow, stricter(factory.tree()), now=factory.now() - expiry_s + 3)
    sleep(4)
    assert request not in factory.flow.state().open_requests(factory.now()), "rejected by default once it expires"
    try:
        factory.confirm(request, ALICE)
    except verifier.Refused as exc:
        assert exc.code == codes.REQUEST_EXPIRED
    else:
        raise AssertionError("an expired request was signed")
    again = ap.propose_release(factory.flow, stricter(factory.tree()))  # the kind is free again: the expired one is not open
    assert again != request and factory.flow.state().control.base == before.control.base
