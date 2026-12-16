"""D1: a test-only cell (root driven to forge its source address) never runs in the suites."""
from pathlib import Path

import pytest

from p1.session import FORGED_SOURCE_SUITE, TEST_ONLY_FORGED_SOURCE, check_test_only

pytestmark = pytest.mark.unit

TESTS_DIR = Path(__file__).resolve().parent
TEST_ONLY_ARGUMENT = "test_only="
OTHER_SUITES = ("test_stub_containment.py", "test_real_agent_containment.py", "test_calibration.py", "")


def test_only_the_forged_source_suite_may_run_a_test_only_cell():
    check_test_only(FORGED_SOURCE_SUITE, TEST_ONLY_FORGED_SOURCE)
    for suite in OTHER_SUITES:
        check_test_only(suite, "")
        with pytest.raises(ValueError, match=FORGED_SOURCE_SUITE):
            check_test_only(suite, TEST_ONLY_FORGED_SOURCE)


def test_no_other_test_file_asks_for_a_test_only_cell():
    users = sorted(p.name for p in TESTS_DIR.glob("test_*.py")
                   if TEST_ONLY_ARGUMENT in p.read_text() and p.name != Path(__file__).name)
    assert users == [FORGED_SOURCE_SUITE]
