"""The harness's client for the shared gateway (record `p10-metered-calls-from-a-host-process`).

`http.client` to the gateway on loopback. No key, no tools, no beta headers, no sampling parameters, no fallback
model. Every call is checked against the per-call ceiling before it is sent, and written to the harness's ledger
with its step, usage and cost (never its text).
"""

from __future__ import annotations

import http.client
import json
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from factory import events as ev
from factory.gateway import MESSAGE_BUDGET, PriceTable
from factory.ledger import Ledger
from p10 import budget

MODEL_SONNET = "claude-sonnet-5-5"
MODEL_HAIKU = "claude-haiku-5-5"
MODEL_OPUS = "claude-opus-5-5"
MODELS = (MODEL_SONNET, MODEL_HAIKU, MODEL_OPUS)
API_VERSION = "2026-10-21"
DEFAULT_GATEWAY = "http://127.0.0.1:8740"
HAIKU_INPUT_CEILING = 95_000  # above 100,000 Haiku 5.5 costs five times more and the price table has one rate
PROMPT_OVERHEAD_TOKENS = 1500  # system prompt, schema and question, added to the counted content for the ceiling
MAX_RETRIES = 2
TIMEOUT_SECONDS = 650
OUTCOME_OK = "ok"
OUTCOME_REFUSED = "refused"  # the provider's safety filter declined the call
OUTCOME_TRUNCATED = "truncated"  # stopped at max_tokens
OUTCOME_INVALID = "invalid"  # 200, but not the JSON the schema asked for
OUTCOME_OVER_CEILING = "not-sent-over-call-ceiling"
OUTCOME_TOO_LARGE = "not-sent-too-large"
OUTCOME_SOFT_STOP = "not-sent-soft-stop"
OUTCOME_HTTP = "http-{}"
OUTCOME_UNREACHABLE = "gateway-unreachable"
STOP_END_TURN = "end_turn"
STOP_REFUSAL = "refusal"
STOP_MAX_TOKENS = "max_tokens"
STOP_TOOL_USE = "tool_use"
USAGE_KEYS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
RUN = budget.RUN


class BudgetStop(Exception):
    """The cap (soft or the gateway's own) was reached: the run stops starting calls."""


@dataclass
class Reply:
    outcome: str
    data: dict = field(default_factory=dict)  # empty unless the outcome is ok
    usage: dict = field(default_factory=dict)
    cost_usd: float = 0.0
    latency_s: float = 0.0
    model: str = ""
    stop_reason: str = ""

    @property
    def ok(self) -> bool:
        return self.outcome == OUTCOME_OK

    def input_tokens_total(self) -> int:
        return sum(self.usage.get(k, 0) for k in USAGE_KEYS if k != "output_tokens")

    def summary(self) -> dict:
        """What may be kept in records and ledgers: no text."""
        return {"outcome": self.outcome, "usage": self.usage, "cost_usd": round(self.cost_usd, 6),
                "latency_s": round(self.latency_s, 3), "model": self.model, "stop_reason": self.stop_reason}


def worst_case_usd(prices: PriceTable, model: str, input_tokens: int, max_tokens: int) -> float:
    """The most a call can cost: all input written to the cache, and every output token used."""
    price = prices.models[model]
    return (input_tokens * price["cache_write"] + max_tokens * price["output"]) / 1_000_000


def cold_request_usd(prices: PriceTable, model: str, usage: dict) -> float:
    """What the same call costs as a single cold request: every input token at the uncached rate."""
    price = prices.models[model]
    inputs = sum(usage.get(k, 0) for k in USAGE_KEYS if k != "output_tokens")
    return (inputs * price["input"] + usage.get("output_tokens", 0) * price["output"]) / 1_000_000


class GatewayClient:
    def __init__(self, ledger: Ledger, soft_stop: budget.SoftStop | None, base_url: str = "",
                 prices: PriceTable | None = None, *, run: str = RUN, source: str = ev.SOURCE_P10,
                 kind_call: str = ev.KIND_P10_CALL, kind_refused: str = ev.KIND_P10_CALL_REFUSED,
                 in_flight: int = budget.MAX_IN_FLIGHT):
        # The keyword arguments let another prototype use this client under its own run name and event kinds
        # (record `p11-metered-calls-through-its-own-gateway-session`); the defaults are P10's.
        self.run, self.source, self.kind_call, self.kind_refused = run, source, kind_call, kind_refused
        parts = urlsplit(base_url or DEFAULT_GATEWAY)  # looked up at call time, so a test can point it elsewhere
        if parts.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("the P10 client only talks to a gateway on loopback")
        self.host, self.port = parts.hostname, parts.port or 80
        self.ledger = ledger
        self.soft_stop = soft_stop
        self.prices = prices or PriceTable()
        self._in_flight = threading.Semaphore(in_flight)

    # -- transport ---------------------------------------------------------------------------------------------

    def _post(self, path: str, body: dict) -> tuple[int, dict, dict]:
        conn = http.client.HTTPConnection(self.host, self.port, timeout=TIMEOUT_SECONDS)
        try:
            conn.request("POST", path, body=json.dumps(body).encode(),
                         headers={"content-type": "application/json", "anthropic-version": API_VERSION})
            response = conn.getresponse()
            raw = response.read()
            headers = {k.lower(): v for k, v in response.getheaders()}
        finally:
            conn.close()
        try:
            return response.status, json.loads(raw or b"{}"), headers
        except ValueError:
            return response.status, {}, headers

    def _post_with_retries(self, path: str, body: dict) -> tuple[int, dict]:
        for attempt in range(MAX_RETRIES + 1):
            status, payload, headers = self._post(path, body)
            if status not in (429, 500, 502, 503, 529) or attempt == MAX_RETRIES:
                return status, payload
            try:
                wait = float(headers.get("retry-after", ""))
            except ValueError:
                wait = 2.0 * (attempt + 1)
            time.sleep(min(max(wait, 0.5), 60.0))
        return status, payload

    def reachable(self) -> bool:
        try:
            self.count_tokens(MODEL_SONNET, "x")
            return True
        except (OSError, RuntimeError):
            return False

    def count_tokens(self, model: str, text: str) -> int:
        status, payload = self._post_with_retries(ev.GATEWAY_PATH_COUNT_TOKENS, {
            "model": model, "messages": [{"role": "user", "content": text}]})
        if status != 200 or not isinstance(payload.get("input_tokens"), int):
            raise RuntimeError(f"token counting failed with status {status}")
        return payload["input_tokens"]

    # -- one metered call --------------------------------------------------------------------------------------

    def call(self, *, step: str, unit: str, model: str, system: str, content: list[dict], schema: dict, effort: str,
             max_tokens: int, input_tokens: int) -> Reply:
        """One structured-output call. `input_tokens` is the counted size of the content, for the ceilings."""
        refused = self._refusal(step, unit, model, input_tokens + PROMPT_OVERHEAD_TOKENS, max_tokens)
        if refused is not None:
            return refused
        body = {
            "model": model,
            "max_tokens": max_tokens,
            "system": [{"type": "text", "text": system}],
            "messages": [{"role": "user", "content": content}],
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        }
        reply, payload = self._send(model, body)
        if reply.outcome == OUTCOME_INVALID and reply.stop_reason == STOP_END_TURN:
            text = next((b.get("text", "") for b in payload.get("content") or [] if b.get("type") == "text"), "")
            try:
                data = json.loads(text)
                if isinstance(data, dict):
                    reply.data, reply.outcome = data, OUTCOME_OK
            except ValueError:
                pass
        return self._finish(step, unit, reply, effort, payload)

    def converse(self, *, step: str, unit: str, model: str, system: str, messages: list[dict], tools: list[dict],
                 effort: str, max_tokens: int, input_tokens: int) -> tuple[Reply, list[dict]]:
        """One call that declares tools and carries a message list, beside `call` (record
        `p11-the-consumer-declares-tools-and-runs-none`). Returns the reply and its content blocks as the provider
        sent them. The blocks are model output: the caller reduces them to rows and runs nothing. The outcome is ok
        when the model ended its turn or asked for a tool."""
        refused = self._refusal(step, unit, model, input_tokens + PROMPT_OVERHEAD_TOKENS, max_tokens)
        if refused is not None:
            return refused, []
        body = {
            "model": model,
            "max_tokens": max_tokens,
            "system": [{"type": "text", "text": system}],
            "messages": messages,
            "tools": tools,
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": effort},
        }
        reply, payload = self._send(model, body)
        blocks = [b for b in payload.get("content") or [] if isinstance(b, dict)]
        if reply.outcome == OUTCOME_INVALID and reply.stop_reason in (STOP_END_TURN, STOP_TOOL_USE):
            reply.outcome = OUTCOME_OK
        return self._finish(step, unit, reply, effort, payload), blocks

    def _refusal(self, step: str, unit: str, model: str, estimate: int, max_tokens: int) -> Reply | None:
        """The reply for a call the client will not send, written to the ledger; None when the call may go."""
        refusal = ""
        if model not in self.prices.models:
            refusal = OUTCOME_OVER_CEILING
        elif model == MODEL_HAIKU and estimate > HAIKU_INPUT_CEILING:
            refusal = OUTCOME_TOO_LARGE
        elif worst_case_usd(self.prices, model, estimate, max_tokens) > budget.PER_CALL_CEILING_USD:
            refusal = OUTCOME_OVER_CEILING
        elif self.soft_stop is not None and self.soft_stop.reached():
            refusal = OUTCOME_SOFT_STOP
        if not refusal:
            return None
        self.ledger.append(run=self.run, source=self.source, kind=self.kind_refused, step=step, unit=unit,
                           model=model, reason=refusal, input_tokens=estimate, max_tokens=max_tokens)
        if refusal == OUTCOME_SOFT_STOP:
            raise BudgetStop(refusal)
        return Reply(refusal, model=model)

    def _send(self, model: str, body: dict) -> tuple[Reply, dict]:
        """Post one request. The reply is `invalid` until the caller has read the content; refusals, truncation
        and transport failures are already named."""
        started = time.monotonic()
        with self._in_flight:
            try:
                status, payload = self._post_with_retries(ev.GATEWAY_PATH_MESSAGES, body)
            except OSError:
                return Reply(OUTCOME_UNREACHABLE, model=model), {}
        latency = time.monotonic() - started
        if status != 200:
            return Reply(OUTCOME_HTTP.format(status), model=model, latency_s=latency), payload
        usage = {k: (payload.get("usage") or {}).get(k) or 0 for k in USAGE_KEYS}
        served = payload.get("model") or model
        reply = Reply(OUTCOME_INVALID, usage=usage, cost_usd=self.prices.cost(served, usage), latency_s=latency,
                      model=served, stop_reason=payload.get("stop_reason") or "")
        if reply.stop_reason == STOP_REFUSAL:
            reply.outcome = OUTCOME_REFUSED
        elif reply.stop_reason == STOP_MAX_TOKENS:
            reply.outcome = OUTCOME_TRUNCATED
        return reply, payload

    def _finish(self, step: str, unit: str, reply: Reply, effort: str, payload: dict) -> Reply:
        if reply.outcome == OUTCOME_UNREACHABLE:
            return reply  # nothing was sent, so nothing is recorded, as before
        self._record(step, unit, reply, effort)
        if reply.outcome.startswith("http-") and str((payload.get("error") or {}).get("message", "")) == MESSAGE_BUDGET:
            raise BudgetStop("the gateway refused: budget spent")
        return reply

    def _record(self, step: str, unit: str, reply: Reply, effort: str) -> None:
        self.ledger.append(run=self.run, source=self.source, kind=self.kind_call, step=step, unit=unit, effort=effort,
                           cold_request_usd=round(cold_request_usd(self.prices, reply.model, reply.usage), 6)
                           if reply.model in self.prices.models else None, **reply.summary())


def cached_block(text: str) -> dict:
    """A content block the provider may cache: a page's questions share it."""
    return {"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}


def text_block(text: str) -> dict:
    return {"type": "text", "text": text}
