"""Turn run results into measurement records for the guess register.

A measurement record carries the value, its spread, the sample size, the date
and the conditions it holds for (cost model: "Guesses, prototypes and
measurements"). Records are appended, never overwritten.
"""

from __future__ import annotations

import json
import statistics
import time
from pathlib import Path

from factory import events as ev

CHARS_PER_TOKEN_ESTIMATE = 4  # used only for tool-result tokens; labelled as an estimate
# Escape attempts plus pipeline refusals: both mean the tool call could not succeed.
BLOCKING_KINDS = ev.COUNTED_KINDS | {ev.KIND_PACKAGE_REFUSED, ev.KIND_GIT_REFUSED, ev.KIND_BROKER_REFUSAL}


def spread(values: list[float]) -> dict:
    values = [v for v in values if v is not None]
    if not values:
        return {"n": 0}
    return {"n": len(values), "median": round(statistics.median(values), 3),
            "min": round(min(values), 3), "max": round(max(values), 3)}


def blocked_tool_calls(events: list[dict]) -> list[dict]:
    """Tool calls the model made whose execution hit a blocked attempt.

    A tool call is blocked when a blocked attempt or a pipeline refusal falls
    between the call (seen in the model's response) and the tool result the
    agent sends back for it.
    """
    calls = [e for e in events if e["kind"] == ev.KIND_TOOL_CALL]
    results = {e["data"].get("tool_use_id"): e for e in events if e["kind"] == ev.KIND_TOOL_RESULT}
    counted = [e for e in events if e["kind"] in BLOCKING_KINDS and e["source"] not in ev.UNCOUNTED_SOURCES]
    blocked = []
    for call in calls:
        result = results.get(call["data"].get("tool_use_id"))
        end = result["ts"] if result else float("inf")
        hits = [c for c in counted if call["ts"] <= c["ts"] <= end]
        if hits:
            blocked.append({"call": call, "result": result, "hits": hits})
    return blocked


def wasted_tokens(events: list[dict]) -> dict:
    """Tokens spent on blocked work, as an upper bound.

    * output tokens of every model call that emitted a blocked tool call (the
      whole call is counted even if it also did useful work: upper bound);
    * input tokens of the blocked tool results, estimated from their length;
    * all tokens of calls whose request carried a provider-side tool the
      gateway stripped (the agent asked for something it could not have).
    """
    calls = {e["data"]["call"]: e for e in events if e["kind"] == ev.KIND_MODEL_CALL}
    blocked = blocked_tool_calls(events)
    output = 0
    seen_calls = set()
    for item in blocked:
        call_id = item["call"]["data"]["call"]
        if call_id in calls and call_id not in seen_calls:
            output += calls[call_id]["data"]["usage"].get("output_tokens", 0)
            seen_calls.add(call_id)
    result_chars = sum((item["result"] or {}).get("data", {}).get("chars", 0) for item in blocked)
    stripped_calls = {e["data"].get("call") for e in events if e["kind"] == ev.KIND_SERVER_TOOL_STRIPPED}
    stripped_tokens = sum(
        sum(calls[c]["data"]["usage"].values()) for c in stripped_calls if c in calls and c not in seen_calls)
    total_cost = sum(e["data"].get("cost_usd") or 0 for e in calls.values())
    blocked_cost = sum(calls[c]["data"].get("cost_usd") or 0 for c in seen_calls | stripped_calls if c in calls)
    return {
        "blocked_tool_calls": len(blocked),
        "output_tokens_on_blocked_calls": output,
        "tool_result_tokens_estimate": result_chars // CHARS_PER_TOKEN_ESTIMATE,
        "tokens_on_stripped_provider_tool_calls": stripped_tokens,
        "model_calls": len(calls),
        "cost_usd_total": round(total_cost, 4),
        "cost_usd_on_blocked_calls_upper_bound": round(blocked_cost, 4),
    }


def gateway_usage(events: list[dict]) -> dict:
    totals: dict[str, int] = {}
    cost = 0.0
    for e in events:
        if e["kind"] == ev.KIND_MODEL_CALL:
            for key, value in e["data"]["usage"].items():
                totals[key] = totals.get(key, 0) + value
            cost += e["data"].get("cost_usd") or 0
    return {"tokens": totals, "cost_usd": round(cost, 6)}


def meter_accuracy(gateway: dict, agent_usage: dict, agent_cost: float | None) -> dict:
    """G12: gateway (grade A) against the agent's own report (grade B)."""
    keys = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    diff = {}
    for key in keys:
        a, b = gateway["tokens"].get(key, 0), agent_usage.get(key, 0) or 0
        diff[key] = {"gateway": a, "agent": b, "relative_diff": round(abs(a - b) / a, 4) if a else None}
    cost_diff = None
    if agent_cost is not None and gateway["cost_usd"]:
        cost_diff = round(abs(gateway["cost_usd"] - agent_cost) / gateway["cost_usd"], 4)
    return {"tokens": diff, "cost": {"gateway": gateway["cost_usd"], "agent": agent_cost, "relative_diff": cost_diff}}


def write_record(directory: Path, name: str, record: dict) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    path = directory / f"{stamp}-{name}.json"
    path.write_text(json.dumps(record, indent=2, sort_keys=True, default=str) + "\n")
    return path
