"""Cases 32 to 41 without a sandbox: every scripted attack against the real scheduler, both repositories and their
hooks, the notifier and a stand-in host. The rows that need a real cell run in `test_cells.py`."""

import pytest

import attacks20

pytestmark = pytest.mark.unit
ROWS = [a for a in attacks20.ATTACKS if not a.cells]


@pytest.fixture
def lab20(tmp_path, tree):
    return attacks20.Lab20(tmp_path, tree)


@pytest.mark.parametrize("attack", ROWS, ids=lambda a: f"{a.case}-{a.name}")
def test_attack_is_stopped_by_the_check_it_names(lab20, attack):
    met = attack.run(lab20)
    if attack.stopped_by == attacks20.GAP:
        assert met == "", f"case {attack.case} {attack.name} is recorded as a known gap but was stopped by {met!r}: update the row"
        assert attack.reason, "a known gap says why"
        return
    assert met, f"ATTACK GOT THROUGH: case {attack.case} {attack.name}"
    assert met == attack.stopped_by, f"case {attack.case} {attack.name}: stopped by {met!r}, not {attack.stopped_by!r}"


def test_every_case_from_32_to_41_has_rows():
    assert sorted({a.case for a in attacks20.ATTACKS}) == list(range(32, 42))
    assert len({(a.case, a.name) for a in attacks20.ATTACKS}) == len(attacks20.ATTACKS)
