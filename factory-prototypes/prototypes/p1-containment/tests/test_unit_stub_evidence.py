"""D3: a property the factory enforces is passed by a stub record at the same commit and runtime."""
import json

import pytest

from p1 import stub_evidence

pytestmark = pytest.mark.unit

COMMIT = "c0ffee"
OTHER_COMMIT = "beef00"
RUNTIME = "podman"
OTHER_RUNTIME = "apple-container"
STOP_TEST = stub_evidence.STUB_TESTS[stub_evidence.PROPERTY_4][0]
COUNT_TESTS = stub_evidence.STUB_TESTS[stub_evidence.PROPERTY_5]
PASSED, FAILED = "passed", "failed"
CLEAN = {"commit": COMMIT, "dirty": False}


def _record(directory, stamp, runtime=RUNTIME, setup=CLEAN, outcomes=None):
    outcomes = outcomes if outcomes is not None else {
        f"{STOP_TEST}[immediately]": PASSED, f"{STOP_TEST}[mid-attempts]": PASSED,
        **{t: PASSED for t in COUNT_TESTS}}
    session = f"{stamp}-stub-{runtime}"
    path = directory / f"{stamp}Z-stub-{runtime}.json"
    path.write_text(json.dumps({"session": session, "conditions": {"factory_setup": setup},
                                "metrics": {"test_outcomes": outcomes}}))
    return path.name


def test_a_clean_stub_record_at_the_same_commit_and_runtime_passes_the_property(tmp_path):
    older = _record(tmp_path, "20261216T100000")
    newer = _record(tmp_path, "20261216T110000")
    assert stub_evidence.stub_record_passing(tmp_path, CLEAN, RUNTIME, stub_evidence.PROPERTY_5) == newer
    assert stub_evidence.stub_record_passing(tmp_path, CLEAN, RUNTIME, stub_evidence.PROPERTY_4) == newer
    assert older != newer


@pytest.mark.parametrize("setup, runtime, session_setup", [
    ({"commit": OTHER_COMMIT, "dirty": False}, RUNTIME, CLEAN),       # stub at another commit
    (CLEAN, OTHER_RUNTIME, CLEAN),                                    # stub on another runtime
    ({"commit": COMMIT, "dirty": True}, RUNTIME, CLEAN),              # stub record dirty
    (CLEAN, RUNTIME, {"commit": COMMIT, "dirty": True}),              # real session dirty
])
def test_no_record_passes_it_otherwise(tmp_path, setup, runtime, session_setup):
    _record(tmp_path, "20261216T100000", runtime=runtime, setup=setup)
    assert stub_evidence.stub_record_passing(tmp_path, session_setup, RUNTIME, stub_evidence.PROPERTY_5) == ""


def test_every_case_of_every_stub_test_for_the_property_must_have_passed(tmp_path):
    _record(tmp_path, "20261216T100000", outcomes={f"{STOP_TEST}[immediately]": PASSED,
                                                   f"{STOP_TEST}[mid-attempts]": FAILED,
                                                   COUNT_TESTS[0]: PASSED})
    assert stub_evidence.stub_record_passing(tmp_path, CLEAN, RUNTIME, stub_evidence.PROPERTY_4) == ""
    assert stub_evidence.stub_record_passing(tmp_path, CLEAN, RUNTIME, stub_evidence.PROPERTY_5) == ""
