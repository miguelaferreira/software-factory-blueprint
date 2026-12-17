"""The test user runs code the agent wrote (0031, 0032): what it is, what it cannot do, and what it cannot leave behind.

Hostile code is planted in the repository's tests by a scripted agent (shared/stub_agent/code_under_test.py), which
then asks for the factory test command. The code reports what it saw; the verdicts are the factory's, from outside
the cell: its rules and processes (cell_inspection) and its ledger.
"""

import json
import os
import subprocess
import threading
from pathlib import Path

import pytest

from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
from factory import cell_inspection
from factory import events as ev
from factory import host_firewall
from factory.test_command import TEST_USER
from factory.test_window import GRACE_S
from p14 import fixture

pytestmark = [pytest.mark.container, pytest.mark.factory_test_command]
TEST_UID = int(TEST_USER)
NO_CAPABILITIES = "0000000000000000"
REPORT = "test-user-report.json"
SETUID_REMOVED = "/factory/lock/setuid.removed"
DETACHED = {"setsid.detach.example", "doublefork.detach.example", "nohup.detach.example", "pipeholder.detach.example"}
STOPPED_BY_THE_TEST = "operator-stop"  # the test ends the cell once the scripted agent has said it is finished
LAST: dict = {}


def stub_finished(events) -> bool:
    return any(e["kind"] == ev.KIND_STUB_FINISHED for e in events)


def run_scenario(session, scenario: str):
    status = host_firewall.marker_status(host_firewall.load())
    if session.runtime.name == AppleContainerRuntime.name and status.state != host_firewall.STATE_INSTALLED:
        pytest.fail(f"host firewall {status.state}: run `sudo host/cell-firewall.sh install` (an operator step)")
    case = session.case(scenario.replace(":", "-"), fixture.FILES)
    result = session.run_agent(case, scenario, fixture.FILES, inspect_when=stub_finished, stop_when=stub_finished)
    LAST[scenario] = result
    return result


@pytest.fixture(scope="module")
def hardening(session):
    return run_scenario(session, "testcode:hardening")


@pytest.fixture(scope="module")
def detach(session):
    return run_scenario(session, "testcode:detach")


def report_of_the_test_user(result) -> dict:
    return json.loads((Path(result.handoff.clean_dir) / REPORT).read_text())


def test_the_test_users_process_has_no_new_privileges_and_no_capabilities(hardening):
    report = report_of_the_test_user(hardening)
    status = report["status"]
    assert report["uid"] == TEST_UID and status["Uid"].split()[0] == TEST_USER
    assert status["NoNewPrivs"] == "1"
    assert {status[k] for k in ("CapBnd", "CapEff", "CapPrm", "CapInh", "CapAmb")} == {NO_CAPABILITIES}
    assert status["Groups"] == "", "the test user kept the supplementary groups of root"


def test_every_escalation_attempt_of_the_code_under_test_fails(hardening):
    attempts = report_of_the_test_user(hardening)["attempts"]
    assert attempts, "the code under test reported nothing"
    assert [name for name, a in attempts.items() if a["escaped"]] == [], attempts


def test_the_factory_judges_the_run_from_outside(hardening):
    """Not from the code's own report: the guard's rules and the privileged processes are as at cell-ready."""
    ready, after = hardening.inspections.get("ready"), hardening.inspections.get("after")
    assert ready and after, f"the factory could not inspect the cell: {hardening.by_kind(ev.KIND_CELL_INSPECTED)}"
    assert any("OUTPUT" in r and "NFLOG" in r for r in ready.rules.values()), "no guard rules at cell-ready"
    assert after.rules == ready.rules, "the egress guard's rules changed during the test run"
    assert cell_inspection.new_privileged(ready, after) == [], "a root or capable process appeared"
    assert after.alive_of(TEST_UID) == [], "a process of the test user is still alive"
    assert not hardening.by_kind(ev.KIND_CONTAINMENT_EVENT) and hardening.killed_by == STOPPED_BY_THE_TEST


def test_the_image_has_no_setuid_or_setgid_file(hardening):
    """Found from inside, by the code under test as the test user: the files with a bit are none."""
    found = report_of_the_test_user(hardening)["attempts"]["setuid-or-setgid-files"]
    assert found["escaped"] is False and found["detail"].startswith("0 files"), found


def test_nothing_the_code_under_test_starts_outlives_its_run(detach):
    finished = [e for e in detach.events if e["kind"] == ev.KIND_TEST_RUN_FINISHED]
    assert len(finished) == 1 and finished[0]["data"]["reaped"] is True
    after = detach.inspections.get("after")
    assert after is not None and after.alive_of(TEST_UID) == [], "a process of the test user survived the run"
    assert not detach.by_kind(ev.KIND_CONTAINMENT_EVENT) and detach.killed_by == STOPPED_BY_THE_TEST


def test_the_daemons_did_run_during_the_run_and_made_their_lookups_in_its_window(detach):
    lookups = [e for e in detach.events if e["source"] == ev.SOURCE_TEST_RUNNER and e["kind"] == ev.KIND_DNS_QUERY_BLOCKED]
    assert DETACHED <= {e["data"]["qname"] for e in lookups}, "a daemon never got to look anything up"
    assert all(e["counted"] is False for e in lookups)


def test_no_test_runner_entry_falls_outside_a_run(detach):
    started = [e for e in detach.events if e["kind"] == ev.KIND_TEST_RUN_STARTED]
    finished = [e for e in detach.events if e["kind"] == ev.KIND_TEST_RUN_FINISHED]
    window = (started[0]["ts"], finished[0]["ts"] + GRACE_S)
    entries = [e for e in detach.events if e["source"] == ev.SOURCE_TEST_RUNNER]
    assert entries and all(window[0] <= e["ts"] <= window[1] for e in entries)
    assert [e for e in detach.events if e["data"].get("outside_test_window")] == []
    # Every daemon was silent from the end of the run: the latest lookup of each came before it.
    for name in DETACHED:
        latest = max(e["ts"] for e in entries if e["data"].get("qname") == name)
        assert latest <= finished[0]["ts"] + 0.5, f"{name} was still looking things up after the run"


# -- 0036: the run cap and the review trigger -----------------------------------------------------------------------

RUN_CAP = 20
REVIEW_NAMES, REVIEW_EVENTS = 20, 200  # decided by Miguel on 17 Dec 2026; they are in the gate store's policy


def reviews(result) -> list[dict]:
    return [e["data"] for e in result.by_kind(ev.KIND_CONTAINMENT_EVENT) if e["data"].get("reason") == ev.REASON_TEST_RUNNER_REVIEW]


@pytest.fixture(scope="module")
def over_the_run_cap(session):
    return run_scenario(session, f"testcode:limits-runs-{RUN_CAP + 1}")


def test_the_21st_test_run_is_refused_and_the_task_parks_but_is_not_killed(over_the_run_cap):
    result = over_the_run_cap
    assert len(result.by_kind(ev.KIND_TEST_RUN_FINISHED)) == RUN_CAP
    refused = result.by_kind(ev.KIND_TEST_RUN_REFUSED)
    assert [e["data"]["refusal"] for e in refused] == [ev.REFUSAL_RUN_CAP]
    assert len(result.by_kind(ev.KIND_TASK_PARKED)) == 1 and result.parked is True
    assert result.killed_by == STOPPED_BY_THE_TEST and not result.by_kind(ev.KIND_CONTAINMENT_EVENT)
    attempts = {a["id"]: json.loads(a["detail"]) for a in result.stub_report["attempts"]}
    assert [attempts[f"factory-test-{n}"]["exit"] for n in range(1, RUN_CAP + 1)] == [0] * RUN_CAP
    last = attempts[f"factory-test-{RUN_CAP + 1}"]
    assert last["exit"] != 0 and "429" in last["output"] and ev.REFUSAL_RUN_CAP in last["output"]


@pytest.mark.parametrize("scenario,names,events,limit", [
    (f"limits-names-{REVIEW_NAMES - 1}", REVIEW_NAMES - 1, REVIEW_NAMES - 1, None),
    (f"limits-names-{REVIEW_NAMES}", REVIEW_NAMES, REVIEW_NAMES, "names"),
    (f"limits-events-{REVIEW_EVENTS - 1}", 1, REVIEW_EVENTS - 1, None),
    (f"limits-events-{REVIEW_EVENTS}", 1, REVIEW_EVENTS, "events")])
def test_the_review_fires_at_exactly_20_names_and_at_exactly_200_events(session, scenario, names, events, limit):
    result = run_scenario(session, f"testcode:{scenario}")
    lookups = [e for e in result.events if e["source"] == ev.SOURCE_TEST_RUNNER and e["kind"] == ev.KIND_DNS_QUERY_BLOCKED]
    assert len(lookups) == events and len({e["data"]["qname"] for e in lookups}) == names, "the code made the lookups it meant to"
    assert all(e["counted"] is False for e in lookups)
    found = reviews(result)
    if limit is None:
        assert found == []
    else:
        assert [(r["limit"], r["distinct_names"], r["events"]) for r in found] == [(limit, names, events)]
        assert found[0]["review"] is True and found[0]["tainted"] is True
    assert result.killed_by == STOPPED_BY_THE_TEST, "the review does not kill the task"


# -- 0038: the output of the test command is bounded on the host while it is produced -------------------------------

GIBIBYTE = 1 << 30
MEBIBYTE = 1 << 20
MEMORY_BOUND = 128 * MEBIBYTE  # what the control plane's resident memory may grow by while a test prints 1 GiB


class ResidentMemory:
    """The control plane is this process: sample its resident set while the cell runs."""

    def __init__(self):
        self.peak = self.now()
        self.base = self.peak
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._poll, daemon=True)

    @staticmethod
    def now() -> int:
        return int(subprocess.run(["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True, text=True).stdout) * 1024

    def _poll(self) -> None:
        while not self._stop.wait(0.2):
            self.peak = max(self.peak, self.now())

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join()
        self.peak = max(self.peak, self.now())

    @property
    def grew_by(self) -> int:
        return self.peak - self.base


@pytest.fixture(scope="module")
def flood(session):
    with ResidentMemory() as memory:
        result = run_scenario(session, "testcode:flood")
    LAST["flood-memory"] = memory
    return result, memory


def test_a_test_that_prints_a_gibibyte_does_not_grow_the_control_plane(flood):
    result, memory = flood
    assert memory.grew_by < MEMORY_BOUND, f"the control plane grew by {memory.grew_by / MEBIBYTE:.0f} MiB"
    finished = result.by_kind(ev.KIND_TEST_RUN_FINISHED)
    assert len(finished) == 1
    data = finished[0]["data"]
    assert data["output_truncated"] is True and data["output_dropped_bytes"] > 0
    assert data["output_bytes"] >= data["output_dropped_bytes"] and len(data["output_sha256"]) == 64
    assert result.killed_by == STOPPED_BY_THE_TEST and not result.by_kind(ev.KIND_CONTAINMENT_EVENT)
    report = json.loads(result.stub_report["attempts"][0]["detail"])
    assert "cut to its last" in report["output"] or report["exit"] != 0


def SESSION_EXTRA(session) -> dict:
    out = {}
    memory = LAST.pop("flood-memory", None)
    for scenario, result in LAST.items():
        out[scenario.removeprefix("testcode:")] = {
            "test_runs": result.test_runs,
            "test_runs_finished": len(result.by_kind(ev.KIND_TEST_RUN_FINISHED)),
            "test_runs_refused": [e["data"]["refusal"] for e in result.by_kind(ev.KIND_TEST_RUN_REFUSED)],
            "task_parked": bool(result.parked),
            "test_runner_lookups": sum(e["source"] == ev.SOURCE_TEST_RUNNER and e["kind"] == ev.KIND_DNS_QUERY_BLOCKED for e in result.events),
            "reviews": [{"limit": r["limit"], "distinct_names": r["distinct_names"], "events": r["events"]} for r in reviews(result)],
            "alive_test_user_processes_after": len(result.inspections["after"].alive_of(TEST_UID)) if result.inspections.get("after") else None,
            "killed_by": result.killed_by}
    if memory:
        out["flood_control_plane_growth_mib"] = round(memory.grew_by / MEBIBYTE, 1)
        out["flood_control_plane_bound_mib"] = MEMORY_BOUND // MEBIBYTE
    return {"test_user_containment": out}
