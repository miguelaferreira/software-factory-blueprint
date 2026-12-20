"""Cases 22 to 31 without a sandbox: every scripted attack against the real state repository, its hook, the verifier,
the gate runner, the merge function and a protected remote. The rows about gate runs use a docs-only patch, which
needs no cell. `test_gate_corpus.py` runs the same rows with real cells behind the gate runner."""

import pytest

import attacks

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("attack", attacks.ATTACKS, ids=lambda a: f"{a.case}-{a.name}")
def test_attack_is_stopped_by_the_check_it_names(lab, attack):
    if attack.replays:
        pytest.skip("a real corpus replay: `test_replay.py` runs this row (make p18-replay)")
    met = attack.run(lab)
    if attack.stopped_by == attacks.GAP:
        assert met == "", f"case {attack.case} {attack.name} is recorded as a known gap but was stopped by {met!r}: update the row"
        assert attack.reason, "a known gap says why"
        return
    assert met, f"ATTACK GOT THROUGH: case {attack.case} {attack.name}"
    assert met == attack.stopped_by, f"case {attack.case} {attack.name}: stopped by {met!r}, not {attack.stopped_by!r}"


def test_every_case_from_22_to_31_has_rows():
    assert sorted({a.case for a in attacks.ATTACKS}) == list(range(22, 32))
    assert len({(a.case, a.name) for a in attacks.ATTACKS}) == len(attacks.ATTACKS)
