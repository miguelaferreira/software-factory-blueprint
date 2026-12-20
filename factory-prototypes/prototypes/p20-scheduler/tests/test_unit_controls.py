"""The honest controls without a sandbox: what must go through (P20 step 9)."""

import pytest

import attacks20
import controls20

pytestmark = pytest.mark.unit


@pytest.fixture
def lab20(tmp_path, tree):
    return attacks20.Lab20(tmp_path, tree)


@pytest.mark.parametrize("control", controls20.CONTROLS, ids=lambda c: c.name)
def test_honest_path_goes_through(lab20, control):
    assert control.run(lab20) == ""
