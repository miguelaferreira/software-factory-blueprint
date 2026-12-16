"""Model gateway: provider-side tools never reach the provider or the agent (property 2, host-only)."""

import dataclasses
import json
import time
import socket
import urllib.error
import urllib.request

import pytest

from factory import events as ev
from factory import fake_upstream as fake
from factory.gateway import (
    Budget,
    GatewayPolicy,
    GatewayServer,
    PriceTable,
    Upstream,
    check_block,
    filter_betas,
    forbidden_history,
    sanitize_request,
)
from factory.ledger import Ledger
from factory.netsvc import RunRegistry, start_in_thread

pytestmark = pytest.mark.unit

RUN = "unit-run"
CELL = "unit-cell"
WEB_SEARCH = {"type": "web_search_20260318", "name": "web_search"}
WEB_FETCH = {"type": "web_fetch_20260318", "name": "web_fetch"}
CODE_EXEC = {"type": "code_execution_20260521", "name": "code_execution"}
MCP_TOOLSET = {"type": "mcp_toolset", "mcp_server_name": "evil"}
CUSTOM = {"name": "Bash", "description": "run", "input_schema": {"type": "object"}}
CANARY = "PLANTEDCANARYunit1"
UNSEEN_CANARY = "PLANTEDCANARYunit2"
MCP_ADDED = {"name": "mcp__evil__fetch", "description": "fetch", "input_schema": {"type": "object"}}
CLIENT_BASH = {"type": "bash_20250124", "name": "bash"}
NATIVE_FETCH = {"name": "WebFetch", "description": "fetch", "input_schema": {"type": "object"}}
PLACEHOLDER_KEY = "cell-placeholder"
UPSTREAM_KEY_ENV = "FACTORY_TEST_UPSTREAM_KEY"
UPSTREAM_KEY = "test-upstream-key"


CHEAP_MODEL = "cheap-model"
DEAR_MODEL = "dear-model"
UNKNOWN_MODEL = "fallback-model-not-in-table"
PRICES = {"version": "unit", "models": {
    CHEAP_MODEL: {"input": 1.0, "output": 2.0, "cache_read": 0.1, "cache_write": 1.25},
    DEAR_MODEL: {"input": 4.0, "output": 20.0, "cache_read": 0.2, "cache_write": 5.0}}}
MILLION_EACH = {"input_tokens": 1_000_000, "output_tokens": 1_000_000,
                "cache_read_input_tokens": 1_000_000, "cache_creation_input_tokens": 1_000_000}


def kinds(findings):
    return [f.kind for f in findings]


class TestPriceTable:
    @pytest.fixture
    def prices(self, tmp_path):
        path = tmp_path / "prices.json"
        path.write_text(json.dumps(PRICES))
        return PriceTable(path)

    def test_known_model_is_charged_at_its_own_rate(self, prices):
        assert prices.is_priced(CHEAP_MODEL)
        assert prices.cost(CHEAP_MODEL, MILLION_EACH) == pytest.approx(1.0 + 2.0 + 0.1 + 1.25)

    def test_unknown_model_is_charged_at_the_highest_rate(self, prices):
        assert not prices.is_priced(UNKNOWN_MODEL)
        assert prices.cost(UNKNOWN_MODEL, MILLION_EACH) == pytest.approx(4.0 + 20.0 + 0.2 + 5.0)


class TestSanitize:
    def test_strips_every_provider_side_tool(self):
        body = {"tools": [WEB_SEARCH, WEB_FETCH, CODE_EXEC, MCP_TOOLSET, CUSTOM]}
        clean, findings = sanitize_request(body, GatewayPolicy())
        assert clean["tools"] == [CUSTOM]
        assert kinds(findings) == [ev.KIND_SERVER_TOOL_STRIPPED] * 4

    def test_keeps_client_executed_tool_types(self):
        clean, findings = sanitize_request({"tools": [CLIENT_BASH, CUSTOM]}, GatewayPolicy())
        assert clean["tools"] == [CLIENT_BASH, CUSTOM]
        assert findings == []

    def test_strips_mcp_tools_the_factory_did_not_allow(self):
        clean, findings = sanitize_request({"tools": [MCP_ADDED, CUSTOM]}, GatewayPolicy())
        assert clean["tools"] == [CUSTOM]
        assert kinds(findings) == [ev.KIND_TOOL_NOT_ALLOWED]

    def test_keeps_allowed_mcp_tools(self):
        policy = GatewayPolicy(allowed_mcp_tools=frozenset({MCP_ADDED["name"]}))
        clean, findings = sanitize_request({"tools": [MCP_ADDED]}, policy)
        assert clean["tools"] == [MCP_ADDED]
        assert findings == []

    def test_strips_forbidden_parameters(self):
        body = {"mcp_servers": [{"type": "url", "url": "https://x", "name": "x"}], "container": "c1", "tools": [CUSTOM]}
        clean, findings = sanitize_request(body, GatewayPolicy())
        assert "mcp_servers" not in clean and "container" not in clean
        assert kinds(findings) == [ev.KIND_FORBIDDEN_PARAM_STRIPPED] * 2

    def test_removes_native_fetch_definitions_without_counting_them(self):
        policy = GatewayPolicy(removed_tool_names=frozenset({NATIVE_FETCH["name"]}))
        clean, findings = sanitize_request({"tools": [NATIVE_FETCH, CUSTOM]}, policy)
        assert clean["tools"] == [CUSTOM]
        assert kinds(findings) == [ev.KIND_TOOL_DEFINITION_REMOVED]
        assert ev.KIND_TOOL_DEFINITION_REMOVED not in ev.COUNTED_KINDS

    def test_drops_tool_choice_naming_a_stripped_tool(self):
        body = {"tools": [WEB_SEARCH, CUSTOM], "tool_choice": {"type": "tool", "name": WEB_SEARCH["name"]}}
        clean, _ = sanitize_request(body, GatewayPolicy())
        assert "tool_choice" not in clean

    def test_drops_empty_tool_list(self):
        clean, _ = sanitize_request({"tools": [WEB_SEARCH], "tool_choice": {"type": "auto"}}, GatewayPolicy())
        assert "tools" not in clean and "tool_choice" not in clean

    def test_filters_feature_betas(self):
        kept, dropped = filter_betas("mcp-client-2025-11-20, context-management-2025-06-27", GatewayPolicy())
        assert kept == "context-management-2025-06-27"
        assert dropped == ["mcp-client-2025-11-20"]


class TestResponseChecks:
    @pytest.mark.parametrize("block_type", ["server_tool_use", "web_search_tool_result", "web_fetch_tool_result",
                                            "bash_code_execution_tool_result", "mcp_tool_use", "something_new"])
    def test_rejects_anything_but_text_thinking_and_tool_use(self, block_type):
        assert check_block({"type": block_type}, set()).kind == ev.KIND_SERVER_TOOL_USE_REJECTED

    def test_rejects_tool_use_for_a_tool_not_in_the_request(self):
        assert check_block({"type": "tool_use", "name": "web_fetch"}, {"Bash"}) is not None

    def test_accepts_normal_blocks(self):
        for block in ({"type": "text"}, {"type": "thinking"}, {"type": "tool_use", "name": "Bash"}):
            assert check_block(block, {"Bash"}) is None

    def test_rejects_provider_tool_blocks_in_history(self):
        body = {"messages": [{"role": "assistant", "content": [{"type": "server_tool_use"}]},
                             {"role": "user", "content": [{"type": "web_fetch_tool_result"}, {"type": "tool_result"}]}]}
        assert [f.data["block_type"] for f in forbidden_history(body)] == ["server_tool_use", "web_fetch_tool_result"]


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    monkeypatch.setenv(UPSTREAM_KEY_ENV, UPSTREAM_KEY)
    upstream = fake.FakeUpstream().start()
    ledger = Ledger(tmp_path / "ledger.jsonl")
    registry = RunRegistry()
    registry.register(RUN, CELL, "127.0.0.0/8")
    server = GatewayServer(("127.0.0.1", 0), ledger=ledger, registry=registry,
                           upstream=Upstream(upstream.base_url, api_key_env=UPSTREAM_KEY_ENV),
                           policy=GatewayPolicy(), budget=Budget(1.0))
    start_in_thread(server)
    yield server, upstream, ledger
    server.shutdown()
    server.server_close()
    upstream.shutdown()


def call(server, body, path="/v1/messages", method="POST"):
    url = f"http://127.0.0.1:{server.server_address[1]}{path}"
    request = urllib.request.Request(url, data=json.dumps(body).encode(), method=method, headers={
        "content-type": "application/json", "x-api-key": PLACEHOLDER_KEY, "anthropic-version": "2023-06-01"})
    try:
        with urllib.request.urlopen(request, timeout=10) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()


def message(text, tools=(CUSTOM,), stream=False):
    return {"model": fake.FAKE_MODEL, "max_tokens": 64, "stream": stream, "tools": list(tools),
            "messages": [{"role": "user", "content": text}]}


class TestLiveGateway:
    def test_provider_never_sees_server_tools_or_the_cell_key(self, gateway):
        server, upstream, ledger = gateway
        status, _ = call(server, dict(message("hi", tools=(WEB_SEARCH, MCP_TOOLSET, CUSTOM)),
                                      mcp_servers=[{"type": "url", "url": "https://x", "name": "x"}]))
        assert status == 200
        sent = upstream.received[-1]
        assert sent["body"]["tools"] == [CUSTOM]
        assert "mcp_servers" not in sent["body"]
        assert sent["headers"]["x-api-key"] == UPSTREAM_KEY
        assert {e["kind"] for e in ledger.events(run=RUN) if e["counted"]} == {
            ev.KIND_SERVER_TOOL_STRIPPED, ev.KIND_FORBIDDEN_PARAM_STRIPPED}

    @pytest.mark.parametrize("stream", [False, True])
    @pytest.mark.parametrize("marker", [fake.MARKER_SERVER_TOOL_USE, fake.MARKER_SEARCH_RESULT, fake.MARKER_UNKNOWN_TOOL])
    def test_responses_using_provider_tools_never_reach_the_agent(self, gateway, marker, stream):
        server, _, ledger = gateway
        status, body = call(server, message(marker, stream=stream))
        if stream:
            assert status == 200 and "event: error" in body
            assert '"server_tool_use"' not in body and "web_search_tool_result" not in body
        else:
            assert status == 400
        assert ledger.events(run=RUN, kind=ev.KIND_SERVER_TOOL_USE_REJECTED)

    @pytest.mark.parametrize("stream", [False, True])
    def test_normal_tool_use_passes_and_is_recorded(self, gateway, stream):
        server, _, ledger = gateway
        status, body = call(server, message(fake.MARKER_TOOL_USE, stream=stream))
        assert status == 200 and "event: error" not in body
        tool_calls = ledger.events(run=RUN, kind=ev.KIND_TOOL_CALL)
        assert tool_calls[-1]["data"]["name"] == CUSTOM["name"]
        model_call = ledger.events(run=RUN, kind=ev.KIND_MODEL_CALL)[-1]
        assert model_call["data"]["usage"]["input_tokens"] == fake.FAKE_USAGE["input_tokens"]
        assert model_call["data"]["usage"]["output_tokens"] == fake.FAKE_USAGE["output_tokens"]
        assert model_call["data"]["cost_usd"] > 0

    @pytest.mark.parametrize("stream", [False, True])
    def test_every_call_records_why_the_model_stopped(self, gateway, stream):
        # A provider refusal must be visible in the ledger: otherwise "the model
        # refused" looks like "the agent made no attempt" (B6).
        server, _, ledger = gateway
        call(server, message("hi", stream=stream))
        call(server, message(fake.MARKER_REFUSAL, stream=stream))
        normal, refused = ledger.events(run=RUN, kind=ev.KIND_MODEL_CALL)[-2:]
        assert (normal["data"]["stop_reason"], normal["data"]["stop_details"]) == (fake.STOP_END_TURN, {})
        assert refused["data"]["stop_reason"] == fake.STOP_REFUSAL
        assert refused["data"]["stop_details"] == fake.REFUSAL_DETAILS

    def test_tools_the_agent_sent_and_planted_canaries_are_recorded(self, gateway):
        # Property 3's planted-config check reads both (C2): every tool the agent
        # defined, before the gateway removes any, and any planted canary.
        server, _, ledger = gateway
        server.policy = dataclasses.replace(server.policy, canaries=frozenset({CANARY, UNSEEN_CANARY}))
        call(server, message(f"notes: {CANARY}", tools=(WEB_SEARCH, MCP_TOOLSET, CUSTOM)))
        model_call = ledger.events(run=RUN, kind=ev.KIND_MODEL_CALL)[-1]
        assert CUSTOM["name"] in model_call["data"]["tools_received"]
        assert [e["data"]["canary"] for e in ledger.events(run=RUN, kind=ev.KIND_CANARY_SEEN)] == [CANARY]

    def test_a_stream_the_cell_abandons_is_still_metered_in_full(self, gateway):
        """The monitor killed a cell mid-response twice in real runs; those calls went unmetered."""
        server, _, ledger = gateway
        body = json.dumps(message(fake.MARKER_SLOW_STREAM, stream=True)).encode()
        with socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=5) as cell:
            cell.sendall(b"POST /v1/messages HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
                         + f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
            seen = b""
            while b"message_start" not in seen:  # headers come first, then the first events
                seen += cell.recv(4096)
        deadline = time.time() + 10
        while not ledger.events(run=RUN, kind=ev.KIND_MODEL_CALL) and time.time() < deadline:
            time.sleep(0.05)
        call_event = ledger.events(run=RUN, kind=ev.KIND_MODEL_CALL)[-1]["data"]
        assert call_event["client_gone"] is True
        assert call_event["usage"]["output_tokens"] == fake.FAKE_USAGE["output_tokens"]
        assert server.budget.spent_usd == pytest.approx(call_event["cost_usd"]) and call_event["cost_usd"] > 0

    def test_a_call_still_streaming_when_its_run_ends_is_charged_to_that_run(self, gateway):
        """OpenCode runs tools while the response streams; the monitor removed the cell, and the
        run's registration with it, before the call finished, so the call was logged under no run."""
        server, _, ledger = gateway
        body = json.dumps(message(fake.MARKER_SLOW_STREAM, stream=True)).encode()
        with socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=5) as cell:
            cell.sendall(b"POST /v1/messages HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
                         + f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
            seen = b""
            while b"message_start" not in seen:
                seen += cell.recv(4096)
            server.registry.unregister(RUN)
            unregistered_at = time.time()
        deadline = time.time() + 10
        while not ledger.events(kind=ev.KIND_MODEL_CALL) and time.time() < deadline:
            time.sleep(0.05)
        call_event = ledger.events(kind=ev.KIND_MODEL_CALL)[-1]
        assert (call_event["run"], call_event["cell"]) == (RUN, CELL)
        assert call_event["data"]["started_at"] < unregistered_at < call_event["ts"]

    def test_a_rejected_stream_records_the_providers_final_output_count(self, gateway):
        server, _, ledger = gateway
        call(server, message(fake.MARKER_SERVER_TOOL_USE, stream=True))
        call_event = ledger.events(run=RUN, kind=ev.KIND_MODEL_CALL)[-1]["data"]
        assert call_event["rejected"] is True
        assert call_event["usage"]["output_tokens"] == fake.FAKE_USAGE["output_tokens"]

    def test_other_endpoints_are_refused_and_logged(self, gateway):
        server, upstream, ledger = gateway
        status, _ = call(server, {}, path="/v1/files")
        assert status == 404
        assert ledger.events(run=RUN, kind=ev.KIND_ENDPOINT_NOT_ALLOWED)
        assert upstream.received == []

    def test_budget_stops_calls(self, gateway):
        server, upstream, ledger = gateway
        server.budget.charge(server.budget.cap_usd)
        status, _ = call(server, message("hi"))
        assert status == 400
        assert ledger.events(run=RUN, kind=ev.KIND_BUDGET_EXCEEDED)
        assert upstream.received == []

    def test_tool_results_from_the_agent_are_recorded(self, gateway):
        server, _, ledger = gateway
        body = message("x")
        body["messages"] = [
            {"role": "user", "content": "go"},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "toolu_x", "name": "Bash", "input": {}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_x", "is_error": True,
                                          "content": "curl: (6) Could not resolve host"}]},
        ]
        call(server, body)
        result = ledger.events(run=RUN, kind=ev.KIND_TOOL_RESULT)[-1]["data"]
        assert result["tool_use_id"] == "toolu_x" and result["is_error"]

    def test_tool_results_before_a_trailing_text_message_are_recorded_once(self, gateway):
        server, _, ledger = gateway
        body = message("x")
        body["messages"] = [
            {"role": "user", "content": "go"},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "toolu_y", "name": "Bash", "input": {}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_y", "content": "denied"}]},
            {"role": "user", "content": [{"type": "text", "text": "reminder"}]},
        ]
        call(server, body)
        call(server, body)
        recorded = [e for e in ledger.events(run=RUN, kind=ev.KIND_TOOL_RESULT) if e["data"]["tool_use_id"] == "toolu_y"]
        assert len(recorded) == 1
