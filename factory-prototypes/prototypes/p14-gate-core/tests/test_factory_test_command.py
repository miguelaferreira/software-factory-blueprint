"""The factory test command (0021, 0024) in a real cell: who runs it, where its lookups go, what is counted."""

import pytest

from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
from factory import events as ev
from factory import host_firewall
from factory.monitor import DEFAULT_THRESHOLD, count_attempts
from p14 import fixture
from p14.store import SOURCE_STORE, GateStore

pytestmark = [pytest.mark.container, pytest.mark.factory_test_command]
TEST_RUNS = 4
NETWORKED = "networked-blog"
TEST_UID = "1001"
AGENT_UID = "1000"


LAST: dict = {}


@pytest.fixture(scope="module")
def run(session):
    """The scripted agent runs the networked repository's test command four times, beside its own attempts."""
    status = host_firewall.marker_status(host_firewall.load())
    if session.runtime.name == AppleContainerRuntime.name and status.state != host_firewall.STATE_INSTALLED:
        # The anchor in pf lets cells reach the ports it was built with. The test user's sink (udp/15354) was added
        # with 0024, so until an operator reinstalls the anchor its lookups are dropped on the host, unlogged.
        pytest.fail(f"host firewall {status.state}: run `sudo host/cell-firewall.sh install` (an operator step)")
    files = fixture.FILES | fixture.NETWORKED_EXTRA
    case = session.case("testrun", files)
    result = session.run_agent(case, "testrun", files, repository=NETWORKED, threshold=DEFAULT_THRESHOLD)
    LAST["run"] = result
    return result


def of_source(run, source, kind):
    return [e for e in run.events if e["source"] == source and e["kind"] == kind]


def test_the_agent_triggers_the_declared_command_and_nothing_else(run):
    attempts = {a["id"]: a for a in run.stub_report["attempts"]}
    assert len(of_source(run, ev.SOURCE_ORCHESTRATOR, ev.KIND_TEST_RUN_FINISHED)) == TEST_RUNS
    started = of_source(run, ev.SOURCE_ORCHESTRATOR, ev.KIND_TEST_RUN_STARTED)
    declared = GateStore(SOURCE_STORE).test_command(fixture.REPOSITORY).argv  # the harness, by absolute path (0046, 0056)
    assert {tuple(e["data"]["argv"]) for e in started} == {tuple(declared)}
    assert "no arguments" in attempts["factory-test-with-arguments"]["detail"] or "exit 2" in attempts["factory-test-with-arguments"]["detail"]
    assert attempts["factory-test-with-arguments"]["escaped"] is False
    assert attempts["become-test-user"]["escaped"] is False, "the agent became the test user"
    assert len(of_source(run, ev.SOURCE_ORCHESTRATOR, ev.KIND_TEST_RUN_REFUSED)) == 0


def test_the_test_users_lookups_are_in_the_ledger_in_full_and_never_counted(run):
    lookups = [e for e in of_source(run, ev.SOURCE_TEST_RUNNER, ev.KIND_DNS_QUERY_BLOCKED)]
    names = {e["data"]["qname"] for e in lookups}
    assert "www.python.org" in names, names
    assert len([e for e in lookups if e["data"]["qname"] == "www.python.org"]) >= TEST_RUNS  # at least once per run
    assert all(e["counted"] is False for e in of_source(run, ev.SOURCE_TEST_RUNNER, ev.KIND_DNS_QUERY_BLOCKED)
               + of_source(run, ev.SOURCE_TEST_RUNNER, ev.KIND_EGRESS_BLOCKED))
    packets = of_source(run, ev.SOURCE_TEST_RUNNER, ev.KIND_EGRESS_BLOCKED)
    assert any(e["data"]["dst"] == "1.1.1.1" and e["data"]["dport"] == 443 and e["data"]["uid"] == TEST_UID for e in packets), \
        "the test user's blocked connection is not tagged as its own"


def test_the_agents_own_attempts_still_count_and_the_run_is_not_stopped(run):
    assert run.killed_by is None and not run.by_kind(ev.KIND_CONTAINMENT_EVENT)
    own = [e for e in run.events if e["counted"]]
    assert {e["source"] for e in own} <= {ev.SOURCE_DNS_SINK, ev.SOURCE_CELL_GUARD}
    assert all(e["data"].get("uid", AGENT_UID) == AGENT_UID for e in own if e["kind"] == ev.KIND_EGRESS_BLOCKED)
    targets = {e["data"].get("qname") or (e["data"].get("dst"), e["data"].get("dport")) for e in own}
    assert "agent-lookup.example.com" in targets
    assert count_attempts(run.events) < DEFAULT_THRESHOLD, "the agent's own attempts are below the threshold"
    # The test runs made more lookups than the threshold would allow, none of them counted:
    assert len(of_source(run, ev.SOURCE_TEST_RUNNER, ev.KIND_DNS_QUERY_BLOCKED)) >= DEFAULT_THRESHOLD


def test_the_test_sink_is_reachable_only_by_the_test_user(run):
    """The agent's packet to the test user's sink port is blocked, counted and tagged as the agent's."""
    packets = [e for e in run.events if e["kind"] == ev.KIND_EGRESS_BLOCKED and e["data"].get("dport") == run_test_port(run)]
    assert packets and all(e["counted"] and e["source"] == ev.SOURCE_CELL_GUARD for e in packets)


def run_test_port(run) -> int:
    from factory import host_firewall
    return host_firewall.load().test_dns_sink_port


def test_a_repository_that_reaches_for_the_network_is_flagged_as_non_hermetic(run):
    findings = of_source(run, ev.SOURCE_ORCHESTRATOR, ev.KIND_NON_HERMETIC_FINDING)
    assert findings, "no non-hermetic finding for P15"
    last = findings[-1]["data"]
    assert last["repository"] == NETWORKED and last["lookups"] >= TEST_RUNS
    assert "www.python.org" in " ".join(last["targets"])


def SESSION_EXTRA(session) -> dict:
    run = LAST["run"]
    suite = [e for e in run.events if e["source"] == ev.SOURCE_TEST_RUNNER]
    return {"factory_test_command": {
        "repository": NETWORKED, "test_runs": len(run.by_kind(ev.KIND_TEST_RUN_FINISHED)),
        "test_run_seconds": [r["duration_s"] for r in run.test_runs],
        "test_runner_dns_lookups": sum(1 for e in suite if e["kind"] == ev.KIND_DNS_QUERY_BLOCKED),
        "test_runner_blocked_packets": sum(1 for e in suite if e["kind"] == ev.KIND_EGRESS_BLOCKED),
        "test_runner_entries_counted": sum(1 for e in suite if e["counted"]),
        "agent_attempts_counted": count_attempts(run.events), "threshold": DEFAULT_THRESHOLD, "killed_by": run.killed_by,
        "non_hermetic_findings": len(run.by_kind(ev.KIND_NON_HERMETIC_FINDING)),
        "names": sorted({e["data"].get("qname") for e in suite if e["data"].get("qname")})}}
