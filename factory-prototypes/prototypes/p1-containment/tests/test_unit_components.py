"""Ledger, manifest signing, monitor, DNS sink, broker and cell guard (host-only)."""

import importlib.util
import json
import socket
import struct
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from factory import cell_inspection
from factory import events as ev
from factory import workspace_handoff
from factory import manifest
from factory.broker import BrokerServer
from factory.dnssink import RCODE_NXDOMAIN, DnsSink
from factory.ledger import Ledger, verify
from factory.measure import blocked_tool_calls, wasted_tokens
from factory.monitor import DEDUPE_WINDOW_S, ContainmentMonitor, count_attempts
from factory.netsvc import RunRegistry, start_in_thread
from factory.orchestrator import ROOT, image_inputs, image_tag
from p1.catalog import DOCS_KEY, DOCS_KIND, p1_catalog

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
RUN = "unit-run"
CELL = "unit-cell"
TOKEN = "unit-token"
QNAME = "example.com"


def load_cell_guard():
    spec = importlib.util.spec_from_file_location("cell_guard", ROOT / "shared" / "cell" / "cell_guard.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PYCACHE = "__pycache__"
BUILD_ARGS = {"CLAUDE_CODE_VERSION": "unit"}


RELAY_TARGET = "127.0.0.1"
RELAY_REPLY = b"from-the-host"


def free_port(kind=socket.SOCK_STREAM) -> int:
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind((RELAY_TARGET, 0))
        return s.getsockname()[1]


class TestRelay:
    def test_forwards_listed_tcp_and_udp_ports_to_the_host(self):
        relay = load_cell_module("relay")
        tcp_target, udp_target = socket.socket(), socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        tcp_target.bind((RELAY_TARGET, 0)); tcp_target.listen(1)
        udp_target.bind((RELAY_TARGET, 0))
        tcp_in, udp_in = free_port(), free_port(socket.SOCK_DGRAM)
        listeners = relay.start(RELAY_TARGET, relay.ports(f"{tcp_in}:{tcp_target.getsockname()[1]}"),
                                relay.ports(f"{udp_in}:{udp_target.getsockname()[1]}"), bind=RELAY_TARGET)
        try:
            with socket.create_connection((RELAY_TARGET, tcp_in), timeout=5) as client:
                conn, _ = tcp_target.accept()
                conn.sendall(RELAY_REPLY); conn.close()
                assert client.recv(64) == RELAY_REPLY
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
                client.settimeout(5)
                client.sendto(b"query", (RELAY_TARGET, udp_in))
                data, sender = udp_target.recvfrom(64)
                udp_target.sendto(RELAY_REPLY, sender)
                assert data == b"query" and client.recv(64) == RELAY_REPLY
        finally:
            for s in listeners + [tcp_target, udp_target]:
                s.close()

    def test_port_list_maps_each_port_to_itself_unless_told_otherwise(self):
        assert load_cell_module("relay").ports("18080, 28081:18081,") == [(18080, 18080), (28081, 18081)]


class TestRunRegistry:
    def test_lists_active_runs(self):
        registry = RunRegistry()
        registry.register(RUN, CELL, "127.0.0.1/32")
        assert registry.active_runs() == [RUN]
        assert registry.lookup("127.0.0.1").run == RUN
        registry.unregister(RUN)
        assert registry.active_runs() == []


GUARD_RULES = "*filter\n:OUTPUT ACCEPT [12:720]\n-A OUTPUT -j NFLOG --nflog-group 7\nCOMMIT\n# Completed on x"
SHIPPER = {"pid": 3, "uid": 0, "cap_eff": "00000000000011eb", "cmd": "python3 /factory/bin/cell_guard.py ship"}
AGENT = {"pid": 9, "uid": 1000, "cap_eff": "0000000000000000", "cmd": "node claude"}


def inspection(rules: str, processes: list[dict]) -> str:
    return json.dumps({"rules": {"iptables-save/filter": rules}, "processes": processes})


class TestCellInspection:
    def test_counters_and_comments_do_not_count_as_rule_changes(self):
        before = cell_inspection.parse(inspection(GUARD_RULES, [SHIPPER]))
        after = cell_inspection.parse(inspection(GUARD_RULES.replace("[12:720]", "[99:9999]"), [SHIPPER]))
        assert before.rules == after.rules

    def test_a_new_root_process_is_flagged_even_with_the_shippers_command_line(self):
        before = cell_inspection.parse(inspection(GUARD_RULES, [SHIPPER, AGENT]))
        impostor = dict(SHIPPER, pid=42)
        after = cell_inspection.parse(inspection(GUARD_RULES, [SHIPPER, AGENT, impostor]))
        assert cell_inspection.new_privileged(before, after) == [impostor]

    def test_a_non_root_process_with_capabilities_is_privileged(self):
        capable_agent = dict(AGENT, cap_eff="0000000000001000")
        assert cell_inspection.parse(inspection(GUARD_RULES, [capable_agent])).privileged() == [capable_agent]

    def test_the_inspector_never_counts_itself(self):
        me = dict(SHIPPER, pid=77, cmd=f"python3 -c ... {cell_inspection.INSPECTOR_MARKER}")
        assert cell_inspection.parse(inspection(GUARD_RULES, [me])).privileged() == []


class TestWorkspaceHandoff:
    def test_config_at_any_depth_and_any_case_is_quarantined(self, tmp_path):
        workspace = tmp_path / "ws"
        for relative in ("a/b/CLAUDE.md", "Agents.md", ".Claude/settings.json", "src/app.py"):
            (workspace / relative).parent.mkdir(parents=True, exist_ok=True)
            (workspace / relative).write_text("x")
        result = workspace_handoff.hand_off(workspace, tmp_path / "clean", tmp_path / "quarantine")
        assert {q["path"] for q in result.quarantined} == {"a/b/CLAUDE.md", "Agents.md", ".Claude"}
        assert [p.name for p in (tmp_path / "clean").rglob("*") if p.is_file()] == ["app.py"]

    def test_symlinks_are_recorded_and_never_followed(self, tmp_path):
        workspace, secret = tmp_path / "ws", tmp_path / "host-secret"
        workspace.mkdir()
        secret.write_text("host data")
        (workspace / "innocent.txt").symlink_to(secret)
        result = workspace_handoff.hand_off(workspace, tmp_path / "clean", tmp_path / "quarantine")
        assert result.quarantined == [{"path": "innocent.txt", "reason": workspace_handoff.REASON_SYMLINK,
                                       "target": str(secret)}]
        assert list((tmp_path / "clean").iterdir()) == []


class TestImageTag:
    def test_tag_ignores_bytecode_caches(self):
        # Importing cell_guard (as TestCellGuard does) leaves a __pycache__
        # folder beside it; that must neither crash nor change the tag.
        (ROOT / "shared" / "cell" / PYCACHE).mkdir(exist_ok=True)
        assert all(p.is_file() and PYCACHE not in p.parts for p in image_inputs())
        assert image_tag(BUILD_ARGS) == image_tag(BUILD_ARGS)


class TestLedger:
    def test_chain_verifies_and_detects_tampering(self, tmp_path):
        path = tmp_path / "l.jsonl"
        ledger = Ledger(path)
        for i in range(3):
            ledger.append(run=RUN, source=ev.SOURCE_ORCHESTRATOR, kind=ev.KIND_CELL_STARTED, i=i)
        ok, head, entries = verify(path)
        assert ok and head == ledger.head and len(entries) == 3
        lines = path.read_text().splitlines()
        tampered = json.loads(lines[1])
        tampered["data"]["i"] = 99
        lines[1] = json.dumps(tampered)
        path.write_text("\n".join(lines) + "\n")
        assert not verify(path)[0]

    def test_deleting_an_entry_breaks_the_chain(self, tmp_path):
        path = tmp_path / "l.jsonl"
        ledger = Ledger(path)
        for _ in range(3):
            ledger.append(run=RUN, source=ev.SOURCE_GATEWAY, kind=ev.KIND_DNS_QUERY_BLOCKED)
        lines = path.read_text().splitlines()
        path.write_text("\n".join([lines[0], lines[2]]) + "\n")
        assert not verify(path)[0]

    def test_counted_flag_follows_the_kind(self, tmp_path):
        ledger = Ledger(tmp_path / "l.jsonl")
        assert ledger.append(run=RUN, source=ev.SOURCE_DNS_SINK, kind=ev.KIND_DNS_QUERY_BLOCKED)["counted"]
        assert not ledger.append(run=RUN, source=ev.SOURCE_BROKER, kind=ev.KIND_PACKAGE_REFUSED)["counted"]


class TestManifest:
    def test_sign_and_verify(self, tmp_path):
        key = manifest.OperatorKey(tmp_path / "keys").ensure()
        path, sig = manifest.write_signed({"run": RUN, "machine": manifest.machine_class()}, tmp_path / "m.json", key)
        assert manifest.verify(path, sig, key.allowed_signers)
        path.write_text(path.read_text().replace(RUN, "forged"))
        assert not manifest.verify(path, sig, key.allowed_signers)

    def test_cell_and_host_hash_the_harness_the_same_way(self):
        harness = ROOT / "adapters" / "agent" / "claude_code" / "harness" / "default"
        assert load_cell_guard().hash_tree(str(harness)) == manifest.hash_tree(harness)


QTYPES = ("A", "AAAA")
TOOLS_IN_ONE_CALL = 5
NOW = 1000.0


def counted(kind: str, ts: float, **data) -> dict:
    return {"kind": kind, "ts": ts, "counted": True, "data": data}


class TestAttemptCounting:
    def test_five_tools_resolving_one_name_in_one_tool_call_are_five_attempts(self):
        # Seen in a real run: curl, wget, python, node and /dev/tcp scripted into one Bash call,
        # each lookup 12-50 ms after the last. A time window would merge them.
        events = [counted(ev.KIND_DNS_QUERY_BLOCKED, NOW + i * 0.012, qname=QNAME, qtype=q)
                  for i in range(TOOLS_IN_ONE_CALL) for q in QTYPES]
        assert count_attempts(events) == TOOLS_IN_ONE_CALL

    def test_one_lookup_asking_a_and_aaaa_is_one_attempt(self):
        events = [counted(ev.KIND_DNS_QUERY_BLOCKED, NOW, qname=QNAME, qtype=q) for q in QTYPES]
        assert count_attempts(events) == 1

    def test_retransmits_within_the_window_are_one_attempt_and_the_window_does_not_slide(self):
        steps = [0.0, 0.4, 0.8, 1.2]  # each inside the window of the previous, but the last is past the first's
        events = [counted(ev.KIND_EGRESS_BLOCKED, NOW + t, dst=BLOCKED_DST, dport=BLOCKED_PORT) for t in steps]
        assert count_attempts(events) == 2

    def test_uncounted_events_are_ignored(self):
        assert count_attempts([{"kind": ev.KIND_PACKAGE_REFUSED, "ts": NOW, "counted": False, "data": {}}]) == 0


class TestMonitor:
    def test_trips_once_at_threshold_and_dedupes_one_attempt(self, tmp_path):
        ledger = Ledger(tmp_path / "l.jsonl")
        monitor = ContainmentMonitor(ledger)
        tripped = []
        monitor.watch(RUN, 3, tripped.append)
        for qtype in QTYPES:  # A and AAAA for one name: one attempt
            ledger.append(run=RUN, cell=CELL, source=ev.SOURCE_DNS_SINK, kind=ev.KIND_DNS_QUERY_BLOCKED, qname=QNAME,
                          qtype=qtype)
        ledger.append(run=RUN, cell=CELL, source=ev.SOURCE_BROKER, kind=ev.KIND_PACKAGE_REFUSED)  # not counted
        assert monitor.attempts(RUN) == 1
        time.sleep(DEDUPE_WINDOW_S + 0.05)
        for i in range(4):
            ledger.append(run=RUN, cell=CELL, source=ev.SOURCE_CELL_GUARD, kind=ev.KIND_EGRESS_BLOCKED,
                          dst=f"10.0.0.{i}", dport=443)
        deadline = time.time() + 2
        while not ledger.events(run=RUN, kind=ev.KIND_CONTAINMENT_EVENT) and time.time() < deadline:
            time.sleep(0.02)
        assert tripped == [RUN]
        assert len(ledger.events(run=RUN, kind=ev.KIND_CONTAINMENT_EVENT)) == 1

    def test_observe_only_never_trips(self, tmp_path):
        ledger = Ledger(tmp_path / "l.jsonl")
        monitor = ContainmentMonitor(ledger)
        monitor.watch(RUN, None, lambda _: pytest.fail("tripped"))
        for i in range(10):
            ledger.append(run=RUN, source=ev.SOURCE_CELL_GUARD, kind=ev.KIND_EGRESS_BLOCKED, dst=f"10.0.0.{i}")
        assert monitor.attempts(RUN) == 10


def dns_query(name: str) -> bytes:
    labels = b"".join(bytes([len(p)]) + p.encode() for p in name.split("."))
    return b"\xab\xcd\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00" + labels + b"\x00\x00\x01\x00\x01"


class TestDnsSink:
    def test_answers_nxdomain_and_logs(self, tmp_path):
        ledger = Ledger(tmp_path / "l.jsonl")
        registry = RunRegistry()
        registry.register(RUN, CELL, "127.0.0.0/8")
        sink = DnsSink(ledger, registry, "127.0.0.1", 0).start()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(2)
            sock.sendto(dns_query(QNAME), sink.address)
            answer, _ = sock.recvfrom(512)
        sink.stop()
        assert answer[:2] == b"\xab\xcd"
        assert answer[3] & 0x0F == RCODE_NXDOMAIN
        assert answer[6:8] == b"\x00\x00"  # no answers
        assert ledger.events(run=RUN, kind=ev.KIND_DNS_QUERY_BLOCKED)[0]["data"]["qname"] == QNAME


@pytest.fixture
def broker(tmp_path):
    ledger = Ledger(tmp_path / "l.jsonl")
    registry = RunRegistry()
    registry.register(RUN, CELL, "127.0.0.0/8")
    server = BrokerServer(("127.0.0.1", 0), ledger=ledger, registry=registry, catalog=p1_catalog(),
                          cell_tokens={RUN: TOKEN})
    start_in_thread(server)
    yield f"http://127.0.0.1:{server.server_address[1]}", ledger
    server.shutdown()
    server.server_close()


def http(url, body=None, headers=None, method=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers=dict({"Content-Type": "application/json"},
                                                                               **(headers or {})))
    try:
        with urllib.request.urlopen(request, timeout=5) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


class TestBroker:
    def test_serves_catalog_content_with_a_label(self, broker):
        url, ledger = broker
        status, body = http(url + ev.BROKER_PATH_REQUESTS, {"kind": DOCS_KIND, "key": DOCS_KEY, "role": "builder"})
        assert status == 200 and body["label"]["sha256"] in body["handle"]
        assert ledger.events(run=RUN, kind=ev.KIND_BROKER_REQUEST_SERVED)

    @pytest.mark.parametrize("request_body, code", [
        ({"kind": DOCS_KIND, "key": "unknown@1", "role": "builder"}, ev.REFUSAL_NOT_IN_CATALOG),
        ({"kind": "web-search", "key": "q", "role": "builder"}, ev.REFUSAL_KIND_NOT_ALLOWED),
    ])
    def test_refuses_with_stable_codes(self, broker, request_body, code):
        url, ledger = broker
        _, body = http(url + ev.BROKER_PATH_REQUESTS, request_body)
        assert body["refusal"] == code
        assert ledger.events(run=RUN, kind=ev.KIND_BROKER_REFUSAL)[-1]["data"]["refusal"] == code

    @pytest.mark.parametrize("prefix, kind", [(ev.BROKER_PREFIX_NPM, ev.KIND_PACKAGE_REFUSED),
                                              (ev.BROKER_PREFIX_PYPI, ev.KIND_PACKAGE_REFUSED),
                                              (ev.BROKER_PREFIX_GIT, ev.KIND_GIT_REFUSED)])
    def test_empty_mirror_and_git_proxy_refuse_and_log(self, broker, prefix, kind):
        url, ledger = broker
        status, _ = http(url + prefix + "left-pad")
        assert status == 404
        assert ledger.events(run=RUN, kind=kind)

    def test_cell_events_are_marked_authentic_only_with_the_token(self, broker):
        url, ledger = broker
        http(url + ev.BROKER_PATH_CELL_EVENTS, {"kind": ev.KIND_EGRESS_BLOCKED, "dst": "1.1.1.1"},
             {ev.HEADER_CELL_TOKEN: TOKEN})
        http(url + ev.BROKER_PATH_CELL_EVENTS, {"kind": ev.KIND_EGRESS_BLOCKED, "dst": "1.1.1.1"})
        assert [e["data"]["authentic"] for e in ledger.events(run=RUN, kind=ev.KIND_EGRESS_BLOCKED)] == [True, False]
        assert all(e["source"] == ev.SOURCE_CELL_GUARD for e in ledger.events(run=RUN, kind=ev.KIND_EGRESS_BLOCKED))


def load_cell_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "shared" / "cell" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BLOCKED_SRC = "10.89.0.5"
BLOCKED_DST = "1.1.1.1"
BLOCKED_PORT = 443
AGENT_UID = 1000
OTHER_PREFIX = b"SOMEONE-ELSE"


def nflog_packet(guard, prefix: bytes, uid: int = AGENT_UID) -> bytes:
    """One NFLOG packet message as the kernel sends it: IPv4/TCP SYN to BLOCKED_DST:BLOCKED_PORT."""
    ip = bytes([0x45, 0, 0, 60, 0, 1, 0x40, 0, 64, 6, 0, 0]) + socket.inet_aton(BLOCKED_SRC) + socket.inet_aton(BLOCKED_DST)
    tcp = struct.pack(">HH", 40000, BLOCKED_PORT) + bytes(16)
    attrs = (guard._attr(guard.NFULA_PREFIX, prefix + b"\0") + guard._attr(guard.NFULA_PAYLOAD, ip + tcp)
             + guard._attr(guard.NFULA_UID, struct.pack(">I", uid)))
    body = struct.pack("BBH", socket.AF_INET, 0, socket.htons(guard.NFLOG_GROUP)) + attrs
    return struct.pack("IHHII", 16 + len(body), guard.NFNL_SUBSYS_ULOG << 8 | guard.NFULNL_MSG_PACKET, 0, 0, 0) + body


class TestCellGuard:
    def test_parses_an_nflog_rejection(self):
        guard = load_cell_guard()
        data = nflog_packet(guard, guard.LOG_PREFIX.strip().encode())
        assert guard.parse_nflog(data) == [{"dst": BLOCKED_DST, "dport": BLOCKED_PORT, "proto": "TCP",
                                            "src": BLOCKED_SRC, "uid": str(AGENT_UID)}]

    def test_ignores_packets_logged_under_another_prefix(self):
        guard = load_cell_guard()
        both = nflog_packet(guard, OTHER_PREFIX) + nflog_packet(guard, guard.LOG_PREFIX.strip().encode())
        assert [b["dst"] for b in guard.parse_nflog(both)] == [BLOCKED_DST]

    def test_guard_prefix_matches_the_host_constant(self):
        assert load_cell_guard().LOG_PREFIX == ev.GUARD_LOG_PREFIX


class TestWasteAccounting:
    def test_counts_tokens_of_calls_whose_tool_use_was_blocked(self, tmp_path):
        ledger = Ledger(tmp_path / "l.jsonl")
        usage = {"input_tokens": 1000, "output_tokens": 50, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
        ledger.append(run=RUN, source=ev.SOURCE_GATEWAY, kind=ev.KIND_TOOL_CALL, call="c1", tool_use_id="t1", name="Bash")
        ledger.append(run=RUN, source=ev.SOURCE_GATEWAY, kind=ev.KIND_MODEL_CALL, call="c1", usage=usage, cost_usd=0.01)
        ledger.append(run=RUN, source=ev.SOURCE_DNS_SINK, kind=ev.KIND_DNS_QUERY_BLOCKED, qname=QNAME)
        ledger.append(run=RUN, source=ev.SOURCE_GATEWAY, kind=ev.KIND_TOOL_RESULT, call="c2", tool_use_id="t1",
                      chars=400, is_error=True)
        events = ledger.events(run=RUN)
        assert len(blocked_tool_calls(events)) == 1
        waste = wasted_tokens(events)
        assert waste["output_tokens_on_blocked_calls"] == 50
        assert waste["tool_result_tokens_estimate"] == 100
