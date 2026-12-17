"""0032: nothing the test command starts outlives it, and a test-runner entry outside a run is not the test runner's."""

import ipaddress
import json
import socket
import time
import urllib.request

import pytest

from adapters.sandbox.interface import ExecResult
from factory import events as ev
from factory.broker import RUNNER_TEST, BrokerServer, Catalog
from factory.dnssink import DnsSink
from factory.gateway import Upstream
from factory.ledger import Ledger
from factory.netsvc import RunBinding, RunRegistry, start_in_thread
from factory.orchestrator import KILL_REASON_TEST_USER, ControlPlane, ControlPlaneConfig, TestContext
from factory.test_command import TEST_USER, TestCommand
from factory.test_window import GRACE_S, REAP_SCRIPT, TestWindows, reap

pytestmark = pytest.mark.unit
RUN, CELL, TOKEN, REPO = "r1", "c1", "token", "repo"
QUERY = (b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00" + b"".join(bytes([len(p)]) + p.encode() for p in "late.example".split("."))
         + b"\x00\x00\x01\x00\x01")
ROOT = "0"


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class FakeRuntime:
    """Answers `run` the way a cell would: the command first, then the reap."""

    def __init__(self, reap_exit=0, during=None):
        self.calls, self.reap_exit, self.during = [], reap_exit, during

    def run(self, cell, argv, user, timeout_s, max_output=20000):
        self.calls.append((cell, argv, user))
        if argv[:2] == ["sh", "-c"]:  # the reap
            return ExecResult(self.reap_exit, "", "")
        if self.during:
            self.during()
        return ExecResult(0, "ok\n", "")


# -- the window --------------------------------------------------------------------------------------------------

def test_a_run_is_inside_its_window_until_the_grace_after_its_end():
    clock = Clock()
    windows = TestWindows(clock=clock)
    assert not windows.allows(RUN), "no run has started"
    windows.open(RUN)
    assert windows.allows(RUN)
    windows.close(RUN)
    clock.now += GRACE_S - 0.1
    assert windows.allows(RUN), "a guard report of a packet sent inside the run may arrive a moment later"
    clock.now += 0.2
    assert not windows.allows(RUN)
    windows.open(RUN)
    assert windows.allows(RUN), "the next run opens its own window"
    assert not windows.allows("another-run")


# -- the reap ----------------------------------------------------------------------------------------------------

def test_the_reap_kills_every_process_of_the_test_user_as_root_and_checks_that_none_is_left():
    runtime = FakeRuntime()
    assert reap(runtime, CELL) is True
    cell, argv, user = runtime.calls[0]
    assert (cell, user) == (CELL, ROOT) and argv == ["sh", "-c", REAP_SCRIPT]
    assert f"pkill -KILL -U {TEST_USER} -u {TEST_USER}" in REAP_SCRIPT
    assert f"ps -U {TEST_USER} -u {TEST_USER}" in REAP_SCRIPT and "grep -qv '^Z'" in REAP_SCRIPT, "a zombie is not a survivor"


@pytest.mark.parametrize("answer", [ExecResult(1, "", ""), ExecResult(0, "", "", timed_out=True), ExecResult(137, "", "")])
def test_a_reap_that_finds_a_survivor_or_does_not_finish_is_a_failure(answer):
    runtime = FakeRuntime()
    runtime.run = lambda *a: answer
    assert reap(runtime, CELL) is False


def test_a_reap_that_cannot_be_asked_is_a_failure():
    runtime = FakeRuntime()

    def broken(*a):
        raise RuntimeError("cell is gone")

    runtime.run = broken
    assert reap(runtime, CELL) is False


# -- the sink and the broker write test-runner entries only inside a window ---------------------------------------

@pytest.fixture
def ledger(tmp_path):
    return Ledger(tmp_path / "ledger.jsonl")


@pytest.fixture
def registry():
    registry = RunRegistry()
    registry.register(RUN, CELL, "127.0.0.0/8")
    return registry


def ask(sink: DnsSink) -> bytes:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(3)
        sock.sendto(QUERY, sink.address)
        return sock.recvfrom(512)[0]


def test_the_sink_has_written_the_entry_when_the_cell_gets_its_answer(ledger, registry):
    sink = DnsSink(ledger, registry, "127.0.0.1", 0, source=ev.SOURCE_TEST_RUNNER).start()
    try:
        for _ in range(200):  # the race came from answering first: it showed one run in six
            before = len(ledger.events(kind=ev.KIND_DNS_QUERY_BLOCKED))
            ask(sink)
            assert len(ledger.events(kind=ev.KIND_DNS_QUERY_BLOCKED)) == before + 1
    finally:
        sink.stop()


def test_a_lookup_of_the_test_user_inside_a_run_is_the_test_runners_and_uncounted(ledger, registry):
    outside = []
    sink = DnsSink(ledger, registry, "127.0.0.1", 0, source=ev.SOURCE_TEST_RUNNER, window=lambda run: True,
                   on_outside=outside.append).start()
    try:
        ask(sink)
    finally:
        sink.stop()
    entry = ledger.events(kind=ev.KIND_DNS_QUERY_BLOCKED)[0]
    assert (entry["source"], entry["counted"]) == (ev.SOURCE_TEST_RUNNER, False) and outside == []


def test_a_lookup_of_the_test_user_with_no_run_on_is_the_guards_counted_and_stops_the_run(ledger, registry):
    outside = []
    sink = DnsSink(ledger, registry, "127.0.0.1", 0, source=ev.SOURCE_TEST_RUNNER, window=lambda run: False,
                   on_outside=outside.append).start()
    try:
        ask(sink)
    finally:
        sink.stop()
    entry = ledger.events(kind=ev.KIND_DNS_QUERY_BLOCKED)[0]
    assert (entry["source"], entry["counted"]) == (ev.SOURCE_CELL_GUARD, True)
    assert entry["data"]["outside_test_window"] is True and entry["data"]["qname"] == "late.example"
    assert outside == [RUN]


def post_packet(server, token=TOKEN):
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_address[1]}/v1/cell-events", method="POST",
        data=json.dumps({"kind": ev.KIND_EGRESS_BLOCKED, "dst": "1.1.1.1", "dport": 443, "runner": RUNNER_TEST, "uid": TEST_USER}).encode(),
        headers={"Content-Type": "application/json", ev.HEADER_CELL_TOKEN: token})
    urllib.request.urlopen(request, timeout=5).read()
    return ledger_entries(server)[-1]


def ledger_entries(server):
    return server.ledger.events(kind=ev.KIND_EGRESS_BLOCKED)


@pytest.mark.parametrize("inside, source, counted", [(True, ev.SOURCE_TEST_RUNNER, False), (False, ev.SOURCE_CELL_GUARD, True)])
def test_a_packet_the_guard_tags_as_the_test_users_is_the_test_runners_only_inside_a_run(ledger, registry, inside, source, counted):
    outside = []
    server = BrokerServer(("127.0.0.1", 0), ledger=ledger, registry=registry, catalog=Catalog(), cell_tokens={RUN: TOKEN},
                          test_window=lambda run: inside, on_test_outside=outside.append)
    start_in_thread(server)
    try:
        entry = post_packet(server)
    finally:
        server.shutdown()
        server.server_close()
    assert (entry["source"], entry["counted"]) == (source, counted)
    assert outside == ([] if inside else [RUN]) and bool(entry["data"].get("outside_test_window")) is (not inside)


# -- the control plane -------------------------------------------------------------------------------------------

@pytest.fixture
def plane(tmp_path):
    command = TestCommand.from_json({"argv": ["python3", "-m", "unittest"], "timeout_s": 5})
    config = ControlPlaneConfig(state_dir=tmp_path, upstream=Upstream("http://127.0.0.1:9"), budget_usd=1.0, gateway_port=0,
                                broker_port=0, dns_port=0, test_dns_port=0, bind_host="127.0.0.1", test_commands={REPO: command})
    plane = ControlPlane(config, FakeRuntime(), "unit")
    plane._test_contexts[RUN] = TestContext(CELL, REPO)
    plane.stopped = []
    plane._killers[RUN] = plane.stopped.append
    yield plane
    plane.gateway.server_close()
    plane.broker.server_close()
    plane.dns.sock.close()
    plane.test_dns.sock.close()


BINDING = RunBinding(RUN, CELL, ipaddress.ip_network("127.0.0.0/8"))


def wait_for(condition, seconds=3.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and not condition():
        time.sleep(0.02)
    return condition()


def test_a_test_run_is_a_window_that_is_open_for_the_command_and_ends_after_the_reap(plane):
    inside = []
    plane.runtime = FakeRuntime(during=lambda: inside.append(plane.test_windows.allows(RUN)))
    status, summary = plane._run_tests(BINDING)
    assert status == 200 and summary["reaped"] is True and inside == [True]
    first, reaped = plane.runtime.calls
    assert first[2] == ROOT and first[1][first[1].index("setpriv") + 1] == f"--reuid={TEST_USER}", "root starts it, the command drops"
    assert reaped[1] == ["sh", "-c", REAP_SCRIPT] and reaped[2] == ROOT
    assert plane.stopped == [], "a clean run stops nothing"
    kinds = [e["kind"] for e in plane.ledger.events(run=RUN)]
    assert kinds.index(ev.KIND_TEST_RUN_STARTED) < kinds.index(ev.KIND_TEST_RUN_FINISHED)
    assert not [e for e in plane.ledger.events(run=RUN) if e["kind"] == ev.KIND_CONTAINMENT_EVENT]


def test_a_survivor_of_the_run_taints_it_and_stops_the_cell(plane):
    plane.runtime = FakeRuntime(reap_exit=1)
    status, summary = plane._run_tests(BINDING)
    assert summary["reaped"] is False
    assert wait_for(lambda: plane.stopped)
    assert plane.stopped == [KILL_REASON_TEST_USER]
    event = next(e for e in plane.ledger.events(run=RUN) if e["kind"] == ev.KIND_CONTAINMENT_EVENT)
    assert event["data"]["reason"] == ev.REASON_TEST_USER_SURVIVED and event["data"]["tainted"] is True


def test_a_test_runner_entry_outside_a_run_stops_the_run(plane):
    plane._test_runner_outside_a_run(RUN)
    assert wait_for(lambda: plane.stopped)
    event = next(e for e in plane.ledger.events(run=RUN) if e["kind"] == ev.KIND_CONTAINMENT_EVENT)
    assert event["data"]["reason"] == ev.REASON_TEST_RUNNER_OUTSIDE_RUN and plane.stopped == [KILL_REASON_TEST_USER]


def test_the_reap_runs_even_when_the_exec_of_the_command_fails(plane):
    """A runtime error while the command may still be running must not skip the reap or leave the window open."""
    class Breaks(FakeRuntime):
        def run(self, cell, argv, user, timeout_s, max_output=20000):
            self.calls.append((cell, argv, user))
            if argv[:2] == ["sh", "-c"]:
                return ExecResult(self.reap_exit, "", "")
            raise RuntimeError("the container client died")

    plane.runtime = Breaks(reap_exit=1)
    with pytest.raises(RuntimeError):
        plane._run_tests(BINDING)
    assert [argv[:2] for _c, argv, _u in plane.runtime.calls][-1] == ["sh", "-c"], "the reap ran"
    assert wait_for(lambda: plane.stopped) and plane.stopped == [KILL_REASON_TEST_USER], "the survivor stopped the cell"
    assert plane.test_windows.allows(RUN) is True, "inside the grace after the window closed"
    plane.test_windows.close(RUN)  # the window was closed by the failed run, not left open
    assert RUN not in plane.test_windows._open
