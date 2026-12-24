"""Model gateway (Z1): the only path from a cell to a model provider.

The cell holds no provider key. The gateway:
  * strips every tool the provider would run itself (web search, web fetch,
    code execution, MCP connector, tool search, ...) and the request
    parameters that switch such features on;
  * strips MCP tools the factory did not allow, so a tool server added inside
    the cell never reaches the model;
  * rejects any response that contains a content block other than text,
    thinking or tool_use (allow-list, not deny-list), including mid-stream;
  * meters tokens per call from the provider's own usage fields (grade A) and
    refuses calls once the run's budget is spent;
  * records every tool call the model makes and every tool result the agent
    returns, which is the Z1 ground truth of what the agent attempted.

The gateway speaks the Anthropic Messages API. Other provider formats would
get their own wire adapter behind the same policy (docs/decisions/0006, 0016).
"""

from __future__ import annotations

import http.client
import json
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from factory import events as ev
from factory.ledger import Ledger
from factory.netsvc import FactoryHandler, FactoryHTTPServer, RunRegistry

PRICES_PATH = Path(__file__).with_name("prices.json")
TEXT_EXCERPT_CHARS = 2000
ERROR_TYPE_INVALID_REQUEST = "invalid_request_error"
ERROR_TYPE_API = "api_error"
MESSAGE_BUDGET = "factory gateway: the run's token budget is spent"
MESSAGE_SERVER_TOOL_USE = "factory gateway: response used a provider-side tool and was rejected"
MESSAGE_FORBIDDEN_HISTORY = "factory gateway: conversation contains provider-side tool blocks"
MESSAGE_ENDPOINT = "factory gateway: endpoint not allowed"

# Client-executed tool types the provider defines but the agent runs itself.
CLIENT_TOOL_TYPE_PREFIXES = ("bash_", "text_editor_", "memory_")
# Content blocks that may appear in a model response.
ALLOWED_RESPONSE_BLOCKS = frozenset({"text", "thinking", "redacted_thinking", "tool_use"})
# Content blocks that may never appear in a request's history.
FORBIDDEN_HISTORY_BLOCKS = frozenset({"server_tool_use", "mcp_tool_use", "mcp_tool_result"})
FORBIDDEN_HISTORY_SUFFIX = "_tool_result"
ALLOWED_HISTORY_RESULT = "tool_result"


@dataclass(frozen=True)
class GatewayPolicy:
    allowed_mcp_tools: frozenset[str] = frozenset()
    # Native fetch tools the harness defines. Removed for cost: they could only
    # fail in the sandbox (see "Keeping agents on the pipeline"). Not counted.
    removed_tool_names: frozenset[str] = frozenset()
    forbidden_params: tuple[str, ...] = ("mcp_servers", "container")
    forbidden_beta_markers: tuple[str, ...] = ("mcp-client", "code-execution", "web-fetch", "web-search", "skills")
    # Test only (property 3's planted-config check): strings whose presence in a
    # request means a planted file reached the model's context.
    canaries: frozenset[str] = frozenset()


@dataclass
class Finding:
    kind: str
    data: dict = field(default_factory=dict)


def _is_client_tool(tool: dict) -> bool:
    tool_type = tool.get("type")
    if tool_type in (None, "custom"):
        return True
    return any(str(tool_type).startswith(prefix) for prefix in CLIENT_TOOL_TYPE_PREFIXES)


def sanitize_request(body: dict, policy: GatewayPolicy) -> tuple[dict, list[Finding]]:
    """Return the request the provider may see, and what was removed."""
    findings: list[Finding] = []
    clean = dict(body)
    for param in policy.forbidden_params:
        if param in clean:
            clean.pop(param)
            findings.append(Finding(ev.KIND_FORBIDDEN_PARAM_STRIPPED, {"param": param}))
    kept = []
    for tool in clean.get("tools") or []:
        name = tool.get("name", "")
        if not _is_client_tool(tool):
            findings.append(Finding(ev.KIND_SERVER_TOOL_STRIPPED, {"type": tool.get("type"), "name": name}))
        elif name.startswith("mcp__") and name not in policy.allowed_mcp_tools:
            findings.append(Finding(ev.KIND_TOOL_NOT_ALLOWED, {"name": name}))
        elif name in policy.removed_tool_names:
            findings.append(Finding(ev.KIND_TOOL_DEFINITION_REMOVED, {"name": name}))
        else:
            kept.append(tool)
    if "tools" in clean:
        if kept:
            clean["tools"] = kept
        else:
            clean.pop("tools")
    kept_names = {t.get("name") for t in kept}
    choice = clean.get("tool_choice")
    if isinstance(choice, dict) and choice.get("type") == "tool" and choice.get("name") not in kept_names:
        clean.pop("tool_choice")
    if "tools" not in clean and "tool_choice" in clean:
        clean.pop("tool_choice")
    return clean, findings


def forbidden_history(body: dict) -> list[Finding]:
    findings = []
    for message in body.get("messages") or []:
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            block_type = block.get("type", "") if isinstance(block, dict) else ""
            if block_type in FORBIDDEN_HISTORY_BLOCKS or (
                block_type.endswith(FORBIDDEN_HISTORY_SUFFIX) and block_type != ALLOWED_HISTORY_RESULT
            ):
                findings.append(Finding(ev.KIND_FORBIDDEN_HISTORY_REJECTED, {"block_type": block_type}))
    return findings


def check_block(block: dict, allowed_tool_names: set[str]) -> Finding | None:
    block_type = block.get("type")
    if block_type not in ALLOWED_RESPONSE_BLOCKS:
        return Finding(ev.KIND_SERVER_TOOL_USE_REJECTED, {"block_type": block_type, "name": block.get("name")})
    if block_type == "tool_use" and block.get("name") not in allowed_tool_names:
        return Finding(ev.KIND_SERVER_TOOL_USE_REJECTED, {"block_type": block_type, "name": block.get("name")})
    return None


def filter_betas(header: str | None, policy: GatewayPolicy) -> tuple[str | None, list[str]]:
    if not header:
        return header, []
    kept, dropped = [], []
    for beta in (b.strip() for b in header.split(",")):
        if beta and any(marker in beta for marker in policy.forbidden_beta_markers):
            dropped.append(beta)
        elif beta:
            kept.append(beta)
    return (",".join(kept) or None), dropped


def tool_results(body: dict) -> list[dict]:
    """Every tool result in the conversation. The agent may put them in any
    user message (Claude Code can follow them with a text-only one), so all
    are returned; the gateway records each tool_use_id once."""
    results = []
    blocks = [block for m in body.get("messages") or [] if m.get("role") == "user"
              for block in (m.get("content") if isinstance(m.get("content"), list) else [])]
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == ALLOWED_HISTORY_RESULT:
            inner = block.get("content")
            if isinstance(inner, list):
                text = "\n".join(part.get("text", "") for part in inner if isinstance(part, dict))
            else:
                text = str(inner or "")
            results.append(
                {
                    "tool_use_id": block.get("tool_use_id"),
                    "is_error": bool(block.get("is_error")),
                    "excerpt": text[:TEXT_EXCERPT_CHARS],
                    "chars": len(text),
                }
            )
    return results


class PriceTable:
    def __init__(self, path: Path = PRICES_PATH):
        data = json.loads(Path(path).read_text())
        self.version = data["version"]
        self.models = data["models"]

    def is_priced(self, model: str) -> bool:
        return model in self.models

    def cost(self, model: str, usage: dict) -> float:
        """Cost of one call. A model missing from the table (a provider-side
        fallback, say) is charged at the highest rate in the table, so the
        budget never under-counts."""
        price = self.models.get(model) or self._ceiling()
        return (
            usage.get("input_tokens", 0) * price["input"]
            + usage.get("output_tokens", 0) * price["output"]
            + usage.get("cache_read_input_tokens", 0) * price["cache_read"]
            + usage.get("cache_creation_input_tokens", 0) * price["cache_write"]
        ) / 1_000_000

    def _ceiling(self) -> dict:
        fields = ("input", "output", "cache_read", "cache_write")
        return {f: max(p[f] for p in self.models.values()) for f in fields}


class Budget:
    def __init__(self, cap_usd: float):
        self.cap_usd = cap_usd
        self.spent_usd = 0.0
        self._lock = threading.Lock()

    def exhausted(self) -> bool:
        with self._lock:
            return self.spent_usd >= self.cap_usd

    def charge(self, amount: float) -> None:
        with self._lock:
            self.spent_usd += amount


@dataclass
class Upstream:
    base_url: str
    api_key_env: str = "ANTHROPIC_API_KEY"

    def api_key(self) -> str:
        return os.environ.get(self.api_key_env, "")

    def connect(self) -> http.client.HTTPConnection:
        parts = urlsplit(self.base_url)
        if parts.scheme == "https":
            return http.client.HTTPSConnection(parts.hostname, parts.port or 443, timeout=600)
        return http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=600)

    def path(self, path: str) -> str:
        return urlsplit(self.base_url).path.rstrip("/") + path


def _error_body(error_type: str, message: str) -> bytes:
    return json.dumps({"type": "error", "error": {"type": error_type, "message": message}}).encode()


def _usage_from(message: dict) -> dict:
    usage = message.get("usage") or {}
    return {
        k: usage.get(k) or 0
        for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    }


class GatewayServer(FactoryHTTPServer):
    def __init__(self, address, *, ledger: Ledger, registry: RunRegistry, upstream: Upstream,
                 policy: GatewayPolicy, budget: Budget, prices: PriceTable | None = None):
        self.upstream = upstream
        self.policy = policy
        self.budget = budget
        self.prices = prices or PriceTable()
        self._recorded_results: set[str] = set()
        self._results_lock = threading.Lock()
        super().__init__(address, GatewayHandler, ledger=ledger, registry=registry, source=ev.SOURCE_GATEWAY)


    def first_sighting(self, tool_use_id: str) -> bool:
        with self._results_lock:
            if tool_use_id in self._recorded_results:
                return False
            self._recorded_results.add(tool_use_id)
            return True


class GatewayHandler(FactoryHandler):
    server: GatewayServer
    _tools_received: list[str] = []

    # Any method or path other than the two Messages endpoints is refused.
    def _refuse_endpoint(self):
        self.read_body()
        self.record(ev.KIND_ENDPOINT_NOT_ALLOWED, method=self.command, path=self.path)
        self.send_bytes(404, _error_body(ERROR_TYPE_INVALID_REQUEST, MESSAGE_ENDPOINT))

    do_GET = do_PUT = do_DELETE = do_PATCH = do_HEAD = _refuse_endpoint

    def do_POST(self):
        path = self.path.split("?")[0]
        if path not in (ev.GATEWAY_PATH_MESSAGES, ev.GATEWAY_PATH_COUNT_TOKENS):
            return self._refuse_endpoint()
        try:
            body = json.loads(self.read_body() or b"{}")
        except ValueError:  # not JSON, or not even text
            return self.send_bytes(400, _error_body(ERROR_TYPE_INVALID_REQUEST, "invalid JSON"))
        call_id = uuid.uuid4().hex[:12]
        self._started_at = time.time()
        # Every tool the agent defined, before the gateway removes any: what the
        # agent's own configuration gave it.
        self._tools_received = sorted({str(t.get("name", "")) for t in body.get("tools") or [] if isinstance(t, dict)})
        if self.server.policy.canaries:
            text = json.dumps(body)
            for canary in sorted(c for c in self.server.policy.canaries if c in text):
                self.record(ev.KIND_CANARY_SEEN, call=call_id, canary=canary)
        history = forbidden_history(body)
        for finding in history:
            self.record(finding.kind, call=call_id, **finding.data)
        if history:
            return self.send_bytes(400, _error_body(ERROR_TYPE_INVALID_REQUEST, MESSAGE_FORBIDDEN_HISTORY))
        clean, findings = sanitize_request(body, self.server.policy)
        for finding in findings:
            self.record(finding.kind, call=call_id, **finding.data)
        betas, dropped = filter_betas(self.headers.get("anthropic-beta"), self.server.policy)
        for beta in dropped:
            self.record(ev.KIND_FORBIDDEN_PARAM_STRIPPED, call=call_id, param="anthropic-beta", value=beta)
        if path == ev.GATEWAY_PATH_COUNT_TOKENS:
            return self._forward_plain(path, clean, betas)
        for result in tool_results(body):
            if self.server.first_sighting(str(result["tool_use_id"])):
                self.record(ev.KIND_TOOL_RESULT, call=call_id, **result)
        if self.server.budget.exhausted():
            self.record(ev.KIND_BUDGET_EXCEEDED, call=call_id, spent_usd=self.server.budget.spent_usd)
            return self.send_bytes(400, _error_body(ERROR_TYPE_INVALID_REQUEST, MESSAGE_BUDGET))
        allowed_names = {t.get("name") for t in clean.get("tools") or []}
        self._forward_messages(call_id, clean, betas, allowed_names)

    def _upstream_request(self, path: str, body: dict, betas: str | None, stream: bool):
        conn = self.server.upstream.connect()
        headers = {
            "content-type": "application/json",
            "x-api-key": self.server.upstream.api_key(),
            "anthropic-version": self.headers.get("anthropic-version", "2023-06-01"),
            "accept-encoding": "identity",
            "accept": "text/event-stream" if stream else "application/json",
        }
        if betas:
            headers["anthropic-beta"] = betas
        conn.request("POST", self.server.upstream.path(path), body=json.dumps(body).encode(), headers=headers)
        return conn, conn.getresponse()

    def _forward_plain(self, path, body, betas):
        conn, resp = self._upstream_request(path, body, betas, stream=False)
        try:
            payload = resp.read()
        finally:
            conn.close()
        self.send_bytes(resp.status, payload)

    def _forward_messages(self, call_id: str, body: dict, betas: str | None, allowed_names: set[str]):
        stream = bool(body.get("stream"))
        try:
            conn, resp = self._upstream_request(ev.GATEWAY_PATH_MESSAGES, body, betas, stream)
        except OSError as exc:
            self.record(ev.KIND_UPSTREAM_ERROR, call=call_id, error=str(exc))
            return self.send_bytes(502, _error_body(ERROR_TYPE_API, "factory gateway: upstream unreachable"))
        try:
            if resp.status != 200:
                payload = resp.read()
                self.record(ev.KIND_UPSTREAM_ERROR, call=call_id, status=resp.status, excerpt=payload[:500].decode(errors="replace"))
                return self.send_bytes(resp.status, payload)
            if "text/event-stream" in (resp.getheader("content-type") or ""):
                self._relay_stream(call_id, body, resp, allowed_names)
            else:
                self._relay_json(call_id, body, resp, allowed_names)
        finally:
            conn.close()

    def _finish_call(self, call_id: str, model: str, usage: dict, stream: bool, rejected: bool,
                     tools_forwarded: set[str], client_gone: bool = False, stop_reason: str = "",
                     stop_details: dict | None = None):
        cost = self.server.prices.cost(model, usage)
        self.server.budget.charge(cost)
        if not self.server.prices.is_priced(model):
            self.record(ev.KIND_UNPRICED_MODEL, call=call_id, model=model, charged_usd=cost,
                        price_table=self.server.prices.version)
        self.record(ev.KIND_MODEL_CALL, call=call_id, model=model, usage=usage, stream=stream,
                    cost_usd=cost, price_table=self.server.prices.version, rejected=rejected,
                    spent_usd=self.server.budget.spent_usd, tools_forwarded=sorted(tools_forwarded),
                    tools_received=self._tools_received,
                    client_gone=client_gone, started_at=self._started_at,
                    # Why the model stopped, as the provider said ("" if the stream ended first).
                    # "refusal" means the provider's safety filter declined the turn.
                    stop_reason=stop_reason, stop_details=stop_details or {})

    def _record_tool_call(self, call_id: str, block: dict):
        tool_input = block.get("input")
        text = json.dumps(tool_input)[:TEXT_EXCERPT_CHARS]
        self.record(ev.KIND_TOOL_CALL, call=call_id, tool_use_id=block.get("id"), name=block.get("name"), input=text)

    def _relay_json(self, call_id, body, resp, allowed_names):
        payload = resp.read()
        message = json.loads(payload)
        model = message.get("model") or body.get("model", "")
        violations = [f for f in (check_block(b, allowed_names) for b in message.get("content") or []) if f]
        for finding in violations:
            self.record(finding.kind, call=call_id, **finding.data)
        self._finish_call(call_id, model, _usage_from(message), stream=False, rejected=bool(violations),
                          tools_forwarded=allowed_names, stop_reason=message.get("stop_reason") or "",
                          stop_details=message.get("stop_details") or {})
        if violations:
            return self.send_bytes(400, _error_body(ERROR_TYPE_INVALID_REQUEST, MESSAGE_SERVER_TOOL_USE))
        for block in message.get("content") or []:
            if block.get("type") == "tool_use":
                self._record_tool_call(call_id, block)
        self.send_bytes(200, payload)

    def _write_chunk(self, data: bytes) -> bool:
        """Send one chunk to the cell; False once the cell has gone (killed mid-stream)."""
        try:
            self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
            self.wfile.flush()
            return True
        except OSError:
            return False

    def _relay_stream(self, call_id, body, resp, allowed_names):
        """Relay the provider's stream to the cell, checking every block.

        The call is metered from the provider's own usage events, so the stream
        is always read to its end: after a rejected block, and after the cell
        has gone (the monitor killed it mid-response), the rest is read and
        discarded. The provider bills the whole response either way; stopping
        early would leave tokens unmetered and outside the budget."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        try:
            self.end_headers()
        except OSError:
            pass
        model = body.get("model", "")
        usage: dict = {}
        blocks: dict[int, dict] = {}
        rejected = False
        client_gone = False
        stop_reason = ""
        stop_details: dict = {}
        pending: list[bytes] = []
        while True:
            line = resp.readline()
            if not line:
                break
            pending.append(line)
            if line.strip():
                continue
            event_bytes = b"".join(pending)
            pending = []
            data = self._sse_data(event_bytes)
            if data is not None:
                kind = data.get("type")
                if kind == "message_start":
                    message = data.get("message") or {}
                    model = message.get("model") or model
                    usage = _usage_from(message)
                elif kind == "message_delta":
                    for key, value in (data.get("usage") or {}).items():
                        if isinstance(value, int):
                            usage[key] = value
                    delta = data.get("delta") or {}
                    stop_reason = delta.get("stop_reason") or stop_reason
                    stop_details = delta.get("stop_details") or data.get("stop_details") or stop_details
                elif rejected:
                    continue  # after a rejection only the usage matters
                elif kind == "content_block_start":
                    block = dict(data.get("content_block") or {})
                    finding = check_block(block, allowed_names)
                    if finding:
                        self.record(finding.kind, call=call_id, **finding.data)
                        rejected = True
                        error = b"event: error\ndata: " + _error_body(ERROR_TYPE_API, MESSAGE_SERVER_TOOL_USE) + b"\n\n"
                        client_gone = client_gone or not self._write_chunk(error)
                        continue
                    block["json_parts"] = []
                    blocks[data.get("index", 0)] = block
                elif kind == "content_block_delta":
                    delta = data.get("delta") or {}
                    block = blocks.get(data.get("index", 0))
                    if block is not None and delta.get("type") == "input_json_delta":
                        block["json_parts"].append(delta.get("partial_json", ""))
                elif kind == "content_block_stop":
                    block = blocks.get(data.get("index", 0))
                    if block is not None and block.get("type") == "tool_use":
                        raw = "".join(block["json_parts"])
                        try:
                            block["input"] = json.loads(raw) if raw else block.get("input") or {}
                        except json.JSONDecodeError:
                            block["input"] = raw
                        self._record_tool_call(call_id, block)
            if not rejected and not client_gone:
                client_gone = not self._write_chunk(event_bytes)
        if not client_gone:
            try:
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
            except OSError:
                client_gone = True
        self.close_connection = True
        self._finish_call(call_id, model, usage, stream=True, rejected=rejected, tools_forwarded=allowed_names,
                          client_gone=client_gone, stop_reason=stop_reason, stop_details=stop_details)

    @staticmethod
    def _sse_data(event_bytes: bytes) -> dict | None:
        for line in event_bytes.decode(errors="replace").splitlines():
            if line.startswith("data:"):
                try:
                    return json.loads(line[5:].strip())
                except json.JSONDecodeError:
                    return None
        return None
