"""How many turns an agent makes after its first fetch (record `p10-cost-of-a-delivery-carried-through-turns`).

    python -m p10.turns

Read from the gateway ledgers of earlier prototypes (P1, P14, P15), which hold real agent runs. Those runs are
containment and gate tasks, not documentation tasks, so the count is a guess with a source. Nothing is written to the
ledgers; only counts are printed.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from factory import events as ev
from p10 import stats
from p10.state import factory_state

FETCH_TOOLS = frozenset({"webfetch", "websearch", "web_fetch", "web_search", "fetch"})
SHELL_TOOLS = frozenset({"bash", "bash_custom", "shell"})
SHELL_FETCH = re.compile(r"\b(curl|wget|git\s+clone|pip3?\s+install|npm\s+(i|install|ci)|uv\s+(add|pip)|/v1/requests)\b")
AGENT_CLAUDE_CODE = "claude-code"
AGENT_OPENCODE = "opencode"
AGENT_OTHER = "other"
REAL_MODEL_PREFIX = "claude-"
RESULT_FILE = "turns.json"
OVERALL = "all"


def fetch_like(name: str, tool_input: str) -> bool:
    lowered = (name or "").lower()
    if lowered in FETCH_TOOLS:
        return True
    return lowered in SHELL_TOOLS and bool(SHELL_FETCH.search(tool_input or ""))


def agent_of(tool_names: set[str]) -> str:
    """Claude Code names its tools `Bash`, `Read`; OpenCode `bash`, `read`."""
    if "Bash" in tool_names or "Read" in tool_names:
        return AGENT_CLAUDE_CODE
    if "bash" in tool_names or "read" in tool_names:
        return AGENT_OPENCODE
    return AGENT_OTHER


def turns_after_first_fetch(events: list[dict]) -> tuple[str, int, int]:
    """(agent, model calls in the run, model calls after the first fetch-like tool result or -1 if there was none)."""
    calls = [e for e in events if e["kind"] == ev.KIND_MODEL_CALL
             and str(e["data"].get("model", "")).startswith(REAL_MODEL_PREFIX)]
    names: set[str] = set()
    for call in calls:
        names |= set(call["data"].get("tools_received") or [])
    results = {e["data"].get("tool_use_id"): e["ts"] for e in events if e["kind"] == ev.KIND_TOOL_RESULT}
    first = None
    for e in events:
        if e["kind"] == ev.KIND_TOOL_CALL and fetch_like(e["data"].get("name", ""), e["data"].get("input", "")):
            first = results.get(e["data"].get("tool_use_id"), e["ts"])
            break
    after = sum(1 for c in calls if c["ts"] > first) if first is not None else -1
    return agent_of(names), len(calls), after


def summary(ledger_dir: Path | None = None) -> dict:
    ledger_dir = ledger_dir or factory_state() / "ledgers"
    per_agent: dict[str, list[int]] = {}
    runs = with_calls = 0
    for path in sorted(Path(ledger_dir).glob("*.jsonl")):
        by_run: dict[str, list[dict]] = {}
        for line in path.read_text().splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            by_run.setdefault(entry.get("run", ""), []).append(entry)
        for events in by_run.values():
            agent, calls, after = turns_after_first_fetch(events)
            runs += 1
            if calls:
                with_calls += 1
                if after >= 0:
                    per_agent.setdefault(agent, []).append(after)
    everything = [n for values in per_agent.values() for n in values]
    out = {"source": "gateway ledgers of P1, P14 and P15 (containment and gate tasks, not documentation tasks)",
           "ledger_files": len(list(Path(ledger_dir).glob("*.jsonl"))), "runs": runs, "runs_with_model_calls": with_calls,
           "runs_with_a_fetch_like_call": len(everything),
           "turns_after_first_fetch": {OVERALL: stats.quantiles(everything)}
           | {agent: stats.quantiles(values) for agent, values in sorted(per_agent.items())}}
    return out


def carried_turns(result: dict) -> list[int]:
    """The T values M5 is priced at: 0 (a single cold request), the median and the p90."""
    overall = result["turns_after_first_fetch"][OVERALL]
    if not overall.get("n"):
        return [0]
    return sorted({0, round(overall["median"]), round(overall["p90"])})


if __name__ == "__main__":
    found = summary()
    (factory_state() / "p10" / RESULT_FILE).write_text(json.dumps(found, indent=1))
    print(json.dumps(found, indent=1))
    print("priced at T =", carried_turns(found))
    sys.exit(0)
