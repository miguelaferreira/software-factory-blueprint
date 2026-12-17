"""0036: the run cap and the review trigger on the uncounted test-runner path."""

import ipaddress
import time

import pytest

from adapters.sandbox.interface import ExecResult
from factory import events as ev
from factory.gateway import Upstream
from factory.ledger import Ledger
from factory.netsvc import RunBinding
from factory.orchestrator import ControlPlane, ControlPlaneConfig, TestContext
from factory.test_command import TestCommand
from factory.test_limits import REVIEW_EVENTS, REVIEW_NAMES, TestLimits, UncountedWatch
from p14.store import SOURCE_STORE, GateStore

pytestmark = pytest.mark.unit
RUN, OTHER, CELL, REPO = "r1", "r2", "c1", "repo"
LIMITS = TestLimits(max_runs=20, review_names=20, review_events=200)  # decided by Miguel on 17 Dec 2026


class Reviews:
    def __init__(self, ledger: Ledger, limits: TestLimits = LIMITS):
        self.seen: list[tuple[str, str, int, int]] = []
        self.watch = UncountedWatch(ledger, limits, lambda run, cell, limit, tally: self.seen.append(
            (run, limit, len(tally.names), tally.events)))

    def settle(self):
        time.sleep(0.15)  # the watch calls back from a thread of its own
        return self.seen


@pytest.fixture
def ledger(tmp_path):
    return Ledger(tmp_path / "ledger.jsonl")


def lookup(ledger, name, run=RUN, source=ev.SOURCE_TEST_RUNNER, kind=ev.KIND_DNS_QUERY_BLOCKED):
    data = {"qname": name} if kind == ev.KIND_DNS_QUERY_BLOCKED else {"dst": name, "dport": 443}
    ledger.append(run=run, cell=CELL, source=source, kind=kind, **data)


def test_the_limits_are_the_operators_decision_and_come_from_the_gate_store(tmp_path):
    assert GateStore.install(SOURCE_STORE, tmp_path / "store").test_limits() == LIMITS
    with pytest.raises(ValueError):
        TestLimits.from_json({"max_runs_per_task": 0, "review_distinct_names": 20, "review_events": 200})


def test_the_review_fires_at_exactly_20_distinct_names_and_not_before(ledger):
    reviews = Reviews(ledger)
    for i in range(19):
        lookup(ledger, f"name{i}.example")
    assert reviews.settle() == []
    lookup(ledger, "name19.example")
    assert reviews.settle() == [(RUN, REVIEW_NAMES, 20, 20)]
    lookup(ledger, "name20.example")
    assert len(reviews.settle()) == 1, "once per limit per task"


def test_the_review_fires_at_exactly_200_events_and_not_before_however_few_the_names(ledger):
    reviews = Reviews(ledger)
    for _ in range(199):
        lookup(ledger, "one-name.example")
    assert reviews.settle() == []
    lookup(ledger, "one-name.example")
    assert reviews.settle() == [(RUN, REVIEW_EVENTS, 1, 200)]


def test_a_run_that_reaches_both_limits_is_reviewed_for_each(ledger):
    reviews = Reviews(ledger)
    for i in range(200):
        lookup(ledger, f"n{i}.example")
    assert [limit for _run, limit, _n, _e in reviews.settle()] == [REVIEW_NAMES, REVIEW_EVENTS]


def test_blocked_packets_count_as_events_and_their_targets_as_names(ledger):
    reviews = Reviews(ledger, TestLimits(20, 3, 5))
    for ip in ("1.1.1.1", "1.1.1.1", "8.8.8.8"):
        lookup(ledger, ip, kind=ev.KIND_EGRESS_BLOCKED)
    assert reviews.settle() == [], "two targets in three events: under both limits"
    lookup(ledger, "9.9.9.9", kind=ev.KIND_EGRESS_BLOCKED)
    assert [s[1:] for s in reviews.settle()] == [(REVIEW_NAMES, 3, 4)]


def test_only_the_test_runners_lookups_count_and_each_run_is_its_own_task(ledger):
    reviews = Reviews(ledger, TestLimits(20, 2, 3))
    for i in range(10):  # the agent's own lookups are counted by the monitor, not here
        lookup(ledger, f"agent{i}.example", source=ev.SOURCE_DNS_SINK)
        lookup(ledger, f"guard{i}.example", source=ev.SOURCE_CELL_GUARD, kind=ev.KIND_EGRESS_BLOCKED)
    ledger.append(run=RUN, cell=CELL, source=ev.SOURCE_TEST_RUNNER, kind=ev.KIND_TEST_RUN_FINISHED)
    assert reviews.settle() == []
    lookup(ledger, "a.example", run=RUN)
    lookup(ledger, "b.example", run=OTHER)
    assert reviews.settle() == [], "one name in each of two tasks is under a limit of two"
    lookup(ledger, "c.example", run=OTHER)
    assert [(s[0], s[1]) for s in reviews.settle()] == [(OTHER, REVIEW_NAMES)]


# -- the control plane -------------------------------------------------------------------------------------------

class Runtime:
    def __init__(self):
        self.calls = []

    def run(self, cell, argv, user, timeout_s, max_output=20000):
        self.calls.append(argv)
        return ExecResult(0, "ok\n", "")


@pytest.fixture
def plane(tmp_path):
    command = TestCommand.from_json({"argv": ["python3", "-m", "unittest"], "timeout_s": 5})
    config = ControlPlaneConfig(state_dir=tmp_path, upstream=Upstream("http://127.0.0.1:9"), budget_usd=1.0, gateway_port=0,
                                broker_port=0, dns_port=0, test_dns_port=0, bind_host="127.0.0.1", test_commands={REPO: command},
                                test_limits=TestLimits(max_runs=3, review_names=20, review_events=200))
    plane = ControlPlane(config, Runtime(), "unit")
    plane._test_contexts[RUN] = TestContext(CELL, REPO)
    plane.stopped = []
    plane._killers[RUN] = plane.stopped.append
    yield plane
    plane.gateway.server_close()
    plane.broker.server_close()
    plane.dns.sock.close()
    plane.test_dns.sock.close()


BINDING = RunBinding(RUN, CELL, ipaddress.ip_network("127.0.0.0/8"))


def kinds(plane, kind):
    return [e for e in plane.ledger.events(run=RUN) if e["kind"] == kind]


def test_the_request_after_the_cap_is_refused_with_429_and_the_task_parks_without_being_killed(plane):
    for _ in range(3):
        status, _summary = plane._run_tests(BINDING)
        assert status == 200
    assert len(plane.runtime.calls) == 6, "three runs and their reaps"
    refused = [plane._run_tests(BINDING) for _ in range(2)]
    assert refused == [(429, {"refusal": ev.REFUSAL_RUN_CAP, "limit": 3})] * 2
    assert len(plane.runtime.calls) == 6, "a refused request runs nothing"
    events = kinds(plane, ev.KIND_TEST_RUN_REFUSED)
    assert [e["data"]["refusal"] for e in events] == [ev.REFUSAL_RUN_CAP] * 2
    assert len(kinds(plane, ev.KIND_TASK_PARKED)) == 1 and kinds(plane, ev.KIND_TASK_PARKED)[0]["data"]["runs"] == 3
    assert plane.stopped == [] and not kinds(plane, ev.KIND_CONTAINMENT_EVENT), "parked, not killed"
    assert plane._test_contexts[RUN].parked is True


def test_the_cap_is_per_task(plane):
    plane._test_contexts[OTHER] = TestContext(CELL, REPO)
    for _ in range(3):
        plane._run_tests(BINDING)
    assert plane._run_tests(BINDING)[0] == 429
    assert plane._run_tests(RunBinding(OTHER, CELL, BINDING.network))[0] == 200


def test_a_review_taints_the_task_and_stops_nothing(plane):
    for i in range(20):
        lookup(plane.ledger, f"name{i}.example")
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and not kinds(plane, ev.KIND_CONTAINMENT_EVENT):
        time.sleep(0.02)
    event = kinds(plane, ev.KIND_CONTAINMENT_EVENT)[0]["data"]
    assert event["reason"] == ev.REASON_TEST_RUNNER_REVIEW and event["review"] is True and event["tainted"] is True
    assert event["limit"] == REVIEW_NAMES and event["distinct_names"] == 20 and event["events"] == 20
    assert plane.stopped == []
