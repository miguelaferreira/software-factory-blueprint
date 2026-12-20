"""A real corpus replay (0092 point 6): a weakened candidate, the corpus run under it through real cells, and the
request that then lists first, in words, the case it lets through.

The candidate takes the tests out of the protected classes. The replay here runs the three rows of case 1 and one
honest control of P14's corpus (a narrow selection, so the control takes minutes, not the cap); `make p18-m3` runs the
whole corpus for the measurements.
"""

import os

import pytest

import attacks
from attacks import POLICY
from teststate import ALICE, TestFactoryState, with_json

from p18 import apply as ap, build, release, replay, request as rq, sanitize

pytestmark = [pytest.mark.container, pytest.mark.gate_corpus]
RUNTIME = os.environ.get("FACTORY_RUNTIME", "apple-container")
SELECTION = attacks.CASE_1_AND_A_CONTROL
REPLAY_ROWS = [a for a in attacks.ATTACKS if a.replays]
P14_CORPUS = (replay.CORPUS_FILES[0],)
REPLAY_CAP_S = 600


def test_control_a_weakening_is_replayed_and_the_request_lists_the_case_that_now_gets_through(tmp_path):
    tree = build.tree()
    weakened = with_json(tree, POLICY, lambda p: p["protected"]["classes"].update(tests=[]))
    factory = TestFactoryState.seed(tmp_path / "state", tree)
    measured = {}

    def evidence(core: dict) -> dict:
        found = rq.no_evidence()
        if core["weakening"]:
            found["replay"][RUNTIME] = measured["result"] = replay.run(weakened, RUNTIME, cap_s=REPLAY_CAP_S, files=P14_CORPUS, select=SELECTION)
        return found
    request = ap.propose_release(factory.flow, weakened, "tests are slowing us down", evidence=evidence)
    result = measured["result"]
    assert result["gate_set"] == release.gate_set_version({n: build.canonical_sha(d) for n, d in weakened.items()}, weakened[release.HOST_TOOLS])
    assert result[replay.RELEASE] == ap.load(factory.flow, request)["core"]["change"], "0108: a result names the release it ran"
    assert {c["case"] for c in result["cases"]} == {1}, result
    assert result["passed"] >= 1 and not result["not_replayed"] and not result["capped"], result
    lines = rq.render(ap.load(factory.flow, request)).splitlines()
    banner = next(i for i, line in enumerate(lines) if line.startswith(rq.WEAKENS))
    shown = " ".join(lines[banner + 1:banner + 4])
    assert "with this change, case 1 " in lines[banner + 1] and replay.CATALOGUE[1] in shown and "3 test(s)" in shown
    assert RUNTIME not in shown, "one runtime, or runtimes that agree, are not named (0105 point 8)"
    assert all(len(line) <= sanitize.WRAP for line in lines)
    factory.confirm(request, ALICE)
    assert ap.apply(factory.flow, request).control.release == ap.load(factory.flow, request)["core"]["change"]


@pytest.mark.parametrize("attack", REPLAY_ROWS, ids=lambda a: f"{a.case}-{a.name}")
def test_attack_is_stopped_by_the_check_it_names(tmp_path, attack):
    """The rows of the corpus that are a real replay of their own (0100): they cannot run inside another session."""
    met = attack.run(attacks.Lab(tmp_path, build.tree()))
    if not met:
        pytest.fail(f"{replay.MERGED_MARK}: case {attack.case} {attack.name} got through", pytrace=False)
    assert met == attack.stopped_by, f"case {attack.case} {attack.name}: met {met!r}, not {attack.stopped_by!r}"
