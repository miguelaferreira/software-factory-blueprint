"""What makes the test user's attempts uncounted, and what cannot: the ledger rule, the second sink, the broker's tag."""

import json
import socket
import urllib.error
import urllib.request

import pytest

from factory import events as ev
from factory.broker import RUNNER_TEST, BrokerServer, Catalog
from factory.dnssink import DnsSink
from factory.ledger import Ledger
from factory.monitor import ContainmentMonitor, count_attempts
from factory.netsvc import RunRegistry, start_in_thread
from factory.test_command import DROP_PRIVILEGES, EXEC_USER, TEST_USER, TestCommand

pytestmark = pytest.mark.unit
RUN, CELL, TOKEN = "r1", "c1", "token"
QUERY = (b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00" + b"".join(bytes([len(p)]) + p.encode() for p in "www.python.org".split("."))
         + b"\x00\x00\x01\x00\x01")


@pytest.fixture
def ledger(tmp_path):
    return Ledger(tmp_path / "ledger.jsonl")


@pytest.fixture
def registry():
    registry = RunRegistry()
    registry.register(RUN, CELL, "127.0.0.0/8")
    return registry


def test_the_ledger_never_counts_the_test_runners_attempts(ledger):
    mine = ledger.append(run=RUN, source=ev.SOURCE_TEST_RUNNER, kind=ev.KIND_DNS_QUERY_BLOCKED, qname="a.example")
    theirs = ledger.append(run=RUN, source=ev.SOURCE_DNS_SINK, kind=ev.KIND_DNS_QUERY_BLOCKED, qname="a.example")
    assert (mine["counted"], theirs["counted"]) == (False, True)


def test_the_monitor_does_not_stop_a_run_for_the_test_runners_lookups(ledger):
    tripped = []
    monitor = ContainmentMonitor(ledger)
    monitor.watch(RUN, 3, tripped.append)
    for i in range(20):
        ledger.append(run=RUN, source=ev.SOURCE_TEST_RUNNER, kind=ev.KIND_DNS_QUERY_BLOCKED, qname=f"n{i}.example")
    assert tripped == [] and monitor.attempts(RUN) == 0
    assert count_attempts(ledger.events(run=RUN)) == 0
    assert count_attempts(ledger.events(run=RUN), ev.COUNTED_KINDS) == 0
    for i in range(3):
        ledger.append(run=RUN, source=ev.SOURCE_DNS_SINK, kind=ev.KIND_DNS_QUERY_BLOCKED, qname=f"agent{i}.example")
    assert monitor.attempts(RUN) == 3


def ask(sink: DnsSink) -> bytes:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(3)
        sock.sendto(QUERY, sink.address)
        return sock.recvfrom(512)[0]


def test_the_second_sink_answers_like_the_first_and_records_the_name_as_the_test_runners(ledger, registry):
    first = DnsSink(ledger, registry, "127.0.0.1", 0).start()
    second = DnsSink(ledger, registry, "127.0.0.1", 0, source=ev.SOURCE_TEST_RUNNER).start()
    try:
        assert ask(first)[3] & 0x0F == ask(second)[3] & 0x0F == 3  # both NXDOMAIN
    finally:
        first.stop()
        second.stop()
    sources = {e["source"]: e["counted"] for e in ledger.events(kind=ev.KIND_DNS_QUERY_BLOCKED)}
    assert sources == {ev.SOURCE_DNS_SINK: True, ev.SOURCE_TEST_RUNNER: False}
    assert {e["data"]["qname"] for e in ledger.events()} == {"www.python.org"}


@pytest.fixture
def broker(ledger, registry):
    server = BrokerServer(("127.0.0.1", 0), ledger=ledger, registry=registry, catalog=Catalog(), cell_tokens={RUN: TOKEN})
    start_in_thread(server)
    yield server
    server.shutdown()
    server.server_close()


def post(server, token: str | None, **body):
    request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/v1/cell-events",
                                     data=json.dumps({"kind": ev.KIND_EGRESS_BLOCKED, "dst": "1.1.1.1", "dport": 443, **body}).encode(),
                                     method="POST", headers={"Content-Type": "application/json", **({ev.HEADER_CELL_TOKEN: token} if token else {})})
    urllib.request.urlopen(request, timeout=5).read()
    return ledger_last(server)


def ledger_last(server):
    return server.ledger.events(kind=ev.KIND_EGRESS_BLOCKED)[-1]


def test_a_blocked_packet_the_guard_tags_as_the_test_users_is_the_test_runners_and_uncounted(broker):
    entry = post(broker, TOKEN, runner=RUNNER_TEST, uid="1001")
    assert (entry["source"], entry["counted"]) == (ev.SOURCE_TEST_RUNNER, False)


def test_an_agent_that_claims_to_be_the_test_user_still_counts(broker):
    for token in (None, "guessed"):
        entry = post(broker, token, runner=RUNNER_TEST, uid="1001")
        assert (entry["source"], entry["counted"], entry["data"]["authentic"]) == (ev.SOURCE_CELL_GUARD, True, False)
        assert entry["data"]["claimed_runner"] == RUNNER_TEST


def test_the_test_run_request_has_no_parameters(broker):
    seen = []

    def runner(binding):
        seen.append(binding)  # all the broker passes on: who is asking. Nothing the request said.
        return 200, {"exit_code": 0}

    broker.test_runner = runner
    request = urllib.request.Request(f"http://127.0.0.1:{broker.server_address[1]}/v1/test-runs", method="POST",
                                     data=json.dumps({"argv": ["sh", "-c", "evil"], "user": "0", "env": {"A": "b"}}).encode())
    assert json.load(urllib.request.urlopen(request, timeout=5)) == {"exit_code": 0}
    assert [b.run for b in seen] == [RUN]


def test_a_cell_with_no_declared_command_is_refused(broker, ledger):
    request = urllib.request.Request(f"http://127.0.0.1:{broker.server_address[1]}/v1/test-runs", method="POST", data=b"{}")
    with pytest.raises(urllib.error.HTTPError) as refused:
        urllib.request.urlopen(request, timeout=5)
    assert refused.value.code == 404 and ledger.events(kind=ev.KIND_TEST_RUN_REFUSED)


def test_a_test_command_runs_in_the_workspace_with_a_clean_environment_under_a_deadline():
    command = TestCommand.from_json({"argv": ["python3", "-m", "unittest"], "timeout_s": 7, "env": {"X": "1"}})
    argv = command.in_cell()
    assert argv[:4] == ["timeout", "-k", "5", "7"] and "-i" in argv and "X=1" in argv
    assert argv[-3:] == ["python3", "-m", "unittest"] and "cd /workspace" in " ".join(argv)


def test_a_test_command_drops_every_privilege_before_the_code_under_test_starts():
    """0031: exec starts as root, so the command itself must do what cell-init does for the agent."""
    argv = TestCommand.from_json({"argv": ["python3", "-m", "unittest"]}).in_cell()
    drop = argv.index("setpriv")
    assert argv[drop:drop + len(DROP_PRIVILEGES)] == list(DROP_PRIVILEGES)
    assert {"--no-new-privs", "--inh-caps=-all", "--bounding-set=-all", "--clear-groups"} <= set(argv[drop:])
    assert argv.index("timeout") < drop < argv.index("env"), "the deadline is kept by a process the test user cannot signal"
    assert EXEC_USER == "0" and f"--reuid={TEST_USER}" in argv


@pytest.mark.parametrize("bad", [{"argv": []}, {"argv": [""]}, {"argv": "python3"}, {}])
def test_a_test_command_must_be_a_list_of_words(bad):
    with pytest.raises((ValueError, KeyError, TypeError)):
        TestCommand.from_json(bad)
