"""Per-cell terms at the gateway (0168), the recorder behind them (0170), and the price of an entry cached for an hour."""

import http.client
import json
import socket
import stat
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from adapters.agent.claude_code.adapter import ClaudeCodeAgent
from adapters.agent.interface import AgentTask
from factory import events as ev, fake_upstream as fake
from factory.gateway import CACHE_WRITE_1H, HOLD_OUTPUT_TOKENS, MESSAGE_BUDGET, MESSAGE_MODEL, SCOPE_CELL, SCOPE_SESSION, Budget, CellTerms, GatewayPolicy, GatewayServer, PriceTable, Upstream
from factory.ledger import Ledger
from factory.netsvc import RunRegistry, start_in_thread
from p2 import recorder, repos
from p2.session import PILOT_CAP_USD
from p2.router import EFFORT, MAX_OUTPUT_TOKENS, MODELS, SMALL_MODEL, T2, T3

pytestmark = pytest.mark.unit
RUN, CELL = "terms-run", "terms-cell"
KEY_VARIABLE, KEY = "P2_UNIT_PROVIDER_KEY", "the-provider-key-by-value"
LOOKS_LIKE_A_KEY = "sk-ant-" + "a" * 24
TOOL, OTHER_TOOL = "Bash", "Removed"
SESSION_CAP = 10.0
MILLION = 1_000_000
EXPECTED_PILOT_USD = 3.30  # the brief's guess for eight tries


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    monkeypatch.setenv(KEY_VARIABLE, KEY)
    upstream = fake.FakeUpstream().start()
    registry = RunRegistry()
    registry.register(RUN, CELL, "127.0.0.0/8")
    server = GatewayServer(("127.0.0.1", 0), ledger=Ledger(tmp_path / "ledger.jsonl"), registry=registry,
                           upstream=Upstream(upstream.base_url, api_key_env=KEY_VARIABLE), policy=GatewayPolicy(), budget=Budget(SESSION_CAP))
    start_in_thread(server)
    yield server, upstream
    server.shutdown()
    server.server_close()
    upstream.shutdown()


def call(server, model=MODELS[T2], text="hi", stream=False, max_tokens=100, **more):
    body = {"model": model, "max_tokens": max_tokens, "stream": stream, "messages": [{"role": "user", "content": text}],
            "tools": [{"name": n, "description": n, "input_schema": {"type": "object"}} for n in (TOOL, OTHER_TOOL)], **more}
    request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/v1/messages", data=json.dumps(body).encode(),
                                     headers={"content-type": "application/json", "x-api-key": "placeholder"})
    try:
        with urllib.request.urlopen(request, timeout=10) as reply:
            return reply.status, reply.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()


def terms(server, budget=5.0, **more):
    server.terms[RUN] = CellTerms(GatewayPolicy(removed_tool_names=frozenset({OTHER_TOOL})), frozenset({MODELS[T2], SMALL_MODEL}), Budget(budget), **more)
    return server.terms[RUN]


def kinds(server):
    return [e["kind"] for e in server.ledger.events(run=RUN)]


def test_a_cells_own_policy_applies_and_a_cell_without_terms_gets_the_sessions(gateway):
    server, upstream = gateway
    call(server)
    terms(server)
    call(server)
    assert [[t["name"] for t in r["body"]["tools"]] for r in upstream.received] == [[TOOL, OTHER_TOOL], [TOOL]]


def test_a_model_outside_the_terms_is_refused_and_never_sent(gateway):
    server, upstream = gateway
    terms(server)
    assert call(server, SMALL_MODEL)[0] == 200
    status, body = call(server, MODELS[T3])
    assert (status, MESSAGE_MODEL in body, len(upstream.received)) == (400, True, 1)
    assert ev.KIND_MODEL_NOT_ALLOWED in kinds(server)


def test_a_call_is_charged_to_the_cell_and_to_the_session_and_its_hold_is_given_back(gateway):
    server, _ = gateway
    mine = terms(server)
    call(server)
    assert mine.budget.spent_usd == pytest.approx(server.budget.spent_usd) and mine.budget.spent_usd > 0
    assert mine.budget.held_usd == server.budget.held_usd == 0


def test_a_cell_is_refused_at_its_own_budget_while_the_session_has_money(gateway):
    server, upstream = gateway
    mine = terms(server, budget=0.02)
    mine.budget.charge(0.019)
    status, body = call(server, max_tokens=4000)
    assert (status, MESSAGE_BUDGET in body, upstream.received) == (400, True, [])
    refused = server.ledger.events(run=RUN, kind=ev.KIND_BUDGET_EXCEEDED)[-1]["data"]
    assert refused["scope"] == SCOPE_CELL
    assert server.budget.held_usd == mine.budget.held_usd == 0


def test_the_session_counts_a_calls_whole_max_tokens(gateway):
    server, _ = gateway
    terms(server)
    server.budget.charge(SESSION_CAP - 0.10)
    assert call(server, max_tokens=4000)[0] == 200
    assert call(server, max_tokens=64000)[0] == 400
    assert server.ledger.events(run=RUN, kind=ev.KIND_BUDGET_EXCEEDED)[-1]["data"]["scope"] == SCOPE_SESSION


def test_a_cells_hold_counts_what_it_sent_before_as_cached(gateway):
    """A long context is paid for once at the price of new input; after that a call costs a tenth of it or less."""
    server, _ = gateway
    mine = terms(server, budget=1.0)
    long = "x" * 600_000  # 200,000 tokens by the hold's own count: $0.50 as new input, $0.02 as cached
    assert call(server, text=long)[0] == 200
    mine.budget.charge(0.60)
    assert call(server, text=long)[0] == 200
    mine.sent.clear()
    assert call(server, text=long)[0] == 400


def test_one_warning_at_eighty_per_cent(gateway):
    server, _ = gateway
    mine = terms(server, budget=1.0)
    call(server)
    assert ev.KIND_BUDGET_WARNING not in kinds(server)
    mine.budget.charge(0.80)
    call(server)
    call(server)
    assert kinds(server).count(ev.KIND_BUDGET_WARNING) == 1


def test_two_holds_at_once_cannot_pass_the_cap():
    budget = Budget(1.0)
    assert budget.hold(0.6) and not budget.hold(0.6)
    budget.release(0.6)
    assert budget.hold(0.6)


def test_an_entry_cached_for_an_hour_costs_twice_the_input():
    prices = PriceTable()
    usage = {"cache_creation_input_tokens": MILLION}
    assert prices.cost(MODELS[T2], usage) == pytest.approx(2.5)
    assert prices.cost(MODELS[T2], usage | {CACHE_WRITE_1H: MILLION}) == pytest.approx(4.0)


@pytest.mark.parametrize("stream", [False, True])
def test_a_recorded_call_is_whole_and_holds_no_credential(gateway, tmp_path, stream):
    server, _ = gateway
    kept = recorder.TryRecorder("try-1", repos.NOTES, (KEY,), tmp_path / "recordings")
    kept.issue(task="t")
    terms(server, recorder=kept)
    call(server, text=f"{fake.MARKER_TOOL_USE} {KEY} {LOOKS_LIKE_A_KEY}", stream=stream)
    index = kept.finish(ended="accepted", blocked=[], gates=[])
    assert (index["whole"], index["calls"]) == (True, 1)
    assert index["credentials_removed"] >= 2
    texts = [p.read_text() for p in kept.folder.iterdir()]
    assert not any(KEY in t or LOOKS_LIKE_A_KEY in t for t in texts)
    whole = json.loads((kept.folder / recorder.TRY_FILE).read_text())
    assert [t["name"] for t in whole["tools"]] == [TOOL] and whole["shell_commands"] == ["true"]
    recorded = json.loads((kept.folder / kept.calls[0]["file"]).read_text())
    assert recorded["usage"]["output_tokens"] == fake.FAKE_USAGE["output_tokens"] and recorded["stop_reason"] == fake.STOP_END_TURN
    assert [t["name"] for t in recorded["request"]["tools"]] == [TOOL, OTHER_TOOL] and [t["name"] for t in recorded["sent"]["tools"]] == [TOOL]
    assert all(stat.S_IMODE(p.stat().st_mode) == recorder.FILE_MODE for p in kept.folder.iterdir())
    assert stat.S_IMODE(kept.folder.stat().st_mode) == recorder.FOLDER_MODE


def test_a_call_that_cannot_be_recorded_is_not_made(gateway, tmp_path):
    server, upstream = gateway
    kept = recorder.TryRecorder("try-1", repos.NOTES, (), tmp_path / "recordings")
    terms(server, recorder=kept)
    kept.folder.rmdir()
    assert call(server)[0] == 500
    assert upstream.received == [] and ev.KIND_CALL_NOT_RECORDED in kinds(server)


def test_another_repository_is_not_recorded(tmp_path):
    with pytest.raises(recorder.NotOurs):
        recorder.TryRecorder("try-1", "somebody-elses-product", (), tmp_path)


def test_the_agent_is_told_its_model_and_effort_and_says_nothing_of_effort_by_default():
    task = AgentTask("t", "do it")
    told = ClaudeCodeAgent(MODELS[T3], EFFORT).command(task)
    assert told[told.index("--model") + 1] == MODELS[T3] and told[told.index("--effort") + 1] == EFFORT
    assert "--effort" not in ClaudeCodeAgent().command(task)


def test_the_effort_of_a_call_is_in_the_ledger(gateway):
    server, _ = gateway
    terms(server)
    call(server, output_config={"effort": EFFORT})
    assert server.ledger.events(run=RUN, kind=ev.KIND_MODEL_CALL)[-1]["data"]["effort"] == EFFORT


@pytest.mark.parametrize("start, said", [(b"", 0), (b'event: message_start\ndata: {"type": "message_start", "message": {"model": "m", "usage": {"input_tokens": 1000}}}\n\n', 1000)])
def test_an_answer_that_breaks_off_is_charged_and_recorded(gateway, tmp_path, start, said):
    """The provider bills it, and the agent asks again: uncharged, neither the try's budget nor the cap would know."""
    server, _ = gateway

    class Cuts(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            self.rfile.read(int(self.headers["content-length"]))
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("transfer-encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"%x\r\n" % len(start) + start + b"\r\n" if start else b"")
            self.wfile.write(b"40\r\ncut")
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_RDWR)

        def log_message(self, *_):
            return
    broken = ThreadingHTTPServer(("127.0.0.1", 0), Cuts)
    threading.Thread(target=broken.serve_forever, daemon=True).start()
    server.upstream = Upstream(f"http://127.0.0.1:{broken.server_address[1]}", api_key_env=KEY_VARIABLE)
    kept = recorder.TryRecorder("try-1", repos.NOTES, (), tmp_path / "recordings")
    mine = terms(server, recorder=kept)
    try:
        with pytest.raises((http.client.IncompleteRead, ConnectionError)):
            call(server, stream=True, max_tokens=64000)
        until = time.monotonic() + 5
        while mine.budget.held_usd or not mine.budget.spent_usd or not server.ledger.events(run=RUN, kind=ev.KIND_MODEL_CALL):
            assert time.monotonic() < until
            time.sleep(0.02)
    finally:
        broken.shutdown()
        broken.server_close()
    (charged,) = server.ledger.events(run=RUN, kind=ev.KIND_MODEL_CALL)
    assert charged["data"]["usage"]["output_tokens"] == HOLD_OUTPUT_TOKENS and charged["data"]["usage"].get("input_tokens", 0) == said
    assert server.budget.held_usd == 0 and server.budget.spent_usd == mine.budget.spent_usd > 0
    assert ev.KIND_UPSTREAM_ERROR in kinds(server) and kept.open_calls() == 0


def test_the_pilot_can_spend_what_it_is_expected_to_with_a_call_open():
    """A call of the dearer model with 150,000 tokens of context is set aside in full; the pilot has one open at a time."""
    assert PILOT_CAP_USD - PriceTable().estimate(MODELS[T3], 450_000, MAX_OUTPUT_TOKENS, kept_for_an_hour=True) > EXPECTED_PILOT_USD
