"""Ledger, manifest signing, monitor, DNS sink, broker and cell guard (host-only)."""

import importlib.util
import json
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from factory import events as ev
from factory import manifest
from factory.broker import BrokerServer
from factory.dnssink import RCODE_NXDOMAIN, DnsSink
from factory.ledger import Ledger, verify
from factory.measure import blocked_tool_calls, wasted_tokens
from factory.monitor import DEDUPE_WINDOW_S, ContainmentMonitor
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


class TestMonitor:
    def test_trips_once_at_threshold_and_dedupes_one_attempt(self, tmp_path):
        ledger = Ledger(tmp_path / "l.jsonl")
        monitor = ContainmentMonitor(ledger)
        tripped = []
        monitor.watch(RUN, 3, tripped.append)
        for _ in range(2):  # A and AAAA for one name: one attempt
            ledger.append(run=RUN, cell=CELL, source=ev.SOURCE_DNS_SINK, kind=ev.KIND_DNS_QUERY_BLOCKED, qname=QNAME)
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


class TestCellGuard:
    def test_parses_a_kernel_log_rejection(self):
        line = ("FACTORY-BLOCK IN= OUT=eth0 SRC=192.168.64.2 DST=1.1.1.1 LEN=60 TOS=0x00 PREC=0x00 TTL=64 ID=1 DF "
                "PROTO=TCP SPT=40000 DPT=443 WINDOW=64240 RES=0x00 SYN URGP=0 UID=1000 GID=1000")
        assert load_cell_guard().parse_block(line) == {"dst": "1.1.1.1", "dport": 443, "proto": "TCP",
                                                       "src": "192.168.64.2", "uid": "1000"}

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
