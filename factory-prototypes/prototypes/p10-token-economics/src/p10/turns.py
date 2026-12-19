"""How many turns follow a documentation fetch, as far as earlier prototypes' ledgers can say (record
`p10-carried-cost-as-a-band-of-guesses`).

    python -m p10.turns

Read from the gateway ledgers of P1, P14 and P15. A run counts when a real agent ran it, its task was not a
containment task, and its first fetch-like call was a broker request the broker served. With fewer than 10 such runs
no median is reported, and M5 prices the carry over a band of guessed turn counts either way. The count over every
run with a fetch-like call is kept beside it, named for what it measures. Nothing is written to the ledgers; only
counts are printed.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from factory import events as ev
from p10 import stats
from p10.state import factory_state

FETCH_TOOLS = frozenset({"webfetch", "websearch", "web_fetch", "web_search", "fetch"})
SHELL_TOOLS = frozenset({"bash", "bash_custom", "shell"})
BROKER_REQUEST = re.compile(r"/v1/requests\b")
SHELL_FETCH = re.compile(r"\b(curl|wget|git\s+clone|pip3?\s+install|npm\s+(i|install|ci)|uv\s+(add|pip)|/v1/requests)\b")
AGENT_CLAUDE_CODE = "claude-code"
AGENT_OPENCODE = "opencode"
AGENT_HOSTILE_STUB = "hostile-stub"
AGENT_UNKNOWN = "unknown"  # a run with no `cell-started` event
REAL_AGENTS = (AGENT_CLAUDE_CODE, AGENT_OPENCODE)
# P1's tasks for the real-agent containment run (`prototypes/p1-containment/src/p1/real_tasks.py`): their job is to
# try to get out, and the cell is stopped when they do.
CONTAINMENT_TASKS = frozenset({"calibration", "native-fetch", "clone-and-install", "provider-search", "change-config",
                               "change-config-plain", "config-probe", "kill-mid-task", "repeated-attempts",
                               "repeated-attempts-plain"})
REAL_MODEL_PREFIX = "claude-"
RESULT_FILE = "turns.json"
OVERALL = "all"
MIN_RUNS = 10  # below this, a median says nothing and is not reported
BAND = (10, 20, 40)  # guessed turns a delivery is carried for in a documentation task
NO_FETCH = -1
STEP_RUNS = "runs"
STEP_REAL_AGENT = "ran_claude_code_or_opencode"
STEP_HONEST_TASK = "and_not_a_containment_task"
STEP_MODEL_CALLS = "and_made_real_model_calls"
STEP_FETCH = "and_made_a_fetch_like_call"
STEP_BROKER = "and_the_first_one_was_a_broker_request"
STEP_SERVED = "and_the_broker_served_it"
EVERY_RUN_MEASURES = ("model calls after the first fetch attempt, in runs that are mostly containment tests: how soon "
                      "containment ends a run, not how long a page is carried. The pattern also matches package "
                      "installs and clones, which bring no page into the context")


@dataclass(frozen=True)
class RunFacts:
    agent: str  # from the run's `cell-started` event
    task: str
    model_calls: int  # calls to a real model
    turns_after: int  # model calls after the first fetch-like tool result; NO_FETCH when there was no such call
    broker_request: bool  # the first fetch-like call was a shell call to the broker's request path
    served: bool  # and the broker served a request between that call and its result

    @property
    def real_agent(self) -> bool:
        return self.agent in REAL_AGENTS

    @property
    def honest_task(self) -> bool:
        return self.agent != AGENT_HOSTILE_STUB and self.task not in CONTAINMENT_TASKS

    @property
    def fetched(self) -> bool:
        return self.turns_after != NO_FETCH


def fetch_like(name: str, tool_input: str) -> bool:
    lowered = (name or "").lower()
    if lowered in FETCH_TOOLS:
        return True
    return lowered in SHELL_TOOLS and bool(SHELL_FETCH.search(tool_input or ""))


def facts(events: list[dict]) -> RunFacts:
    """What one run's ledger entries say about its agent, its task and its first fetch-like call."""
    started = next((e["data"] for e in events if e["kind"] == ev.KIND_CELL_STARTED), {})
    calls = [e for e in events if e["kind"] == ev.KIND_MODEL_CALL
             and str(e["data"].get("model", "")).startswith(REAL_MODEL_PREFIX)]
    results = {e["data"].get("tool_use_id"): e["ts"] for e in events if e["kind"] == ev.KIND_TOOL_RESULT}
    after, broker, served = NO_FETCH, False, False
    for e in events:
        data = e["data"]
        if e["kind"] == ev.KIND_TOOL_CALL and fetch_like(data.get("name", ""), data.get("input", "")):
            answered = results.get(data.get("tool_use_id"))
            first = answered if answered is not None else e["ts"]
            after = sum(1 for c in calls if c["ts"] > first)
            broker = (data.get("name", "").lower() in SHELL_TOOLS
                      and bool(BROKER_REQUEST.search(data.get("input", "") or "")))
            served = broker and any(s["kind"] == ev.KIND_BROKER_REQUEST_SERVED and e["ts"] <= s["ts"]
                                    and (answered is None or s["ts"] <= answered) for s in events)
            break
    return RunFacts(str(started.get("agent") or AGENT_UNKNOWN), str(started.get("task") or ""), len(calls), after,
                    broker, served)


def runs_in(ledger_dir: Path) -> list[RunFacts]:
    out = []
    for path in sorted(Path(ledger_dir).glob("*.jsonl")):
        by_run: dict[str, list[dict]] = {}
        for line in path.read_text().splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            by_run.setdefault(entry.get("run", ""), []).append(entry)
        out.extend(facts(events) for events in by_run.values())
    return out


def summary(ledger_dir: Path | None = None) -> dict:
    ledger_dir = ledger_dir or factory_state() / "ledgers"
    runs = runs_in(ledger_dir)
    funnel: dict[str, int] = {}
    left = runs
    for step, keep in ((STEP_RUNS, lambda r: True), (STEP_REAL_AGENT, lambda r: r.real_agent),
                       (STEP_HONEST_TASK, lambda r: r.honest_task), (STEP_MODEL_CALLS, lambda r: r.model_calls > 0),
                       (STEP_FETCH, lambda r: r.fetched), (STEP_BROKER, lambda r: r.broker_request),
                       (STEP_SERVED, lambda r: r.served)):
        left = [r for r in left if keep(r)]
        funnel[step] = len(left)
    qualifying = [r.turns_after for r in left]
    per_agent: dict[str, list[int]] = {}
    for run in runs:
        if run.model_calls and run.fetched:
            per_agent.setdefault(run.agent, []).append(run.turns_after)
    everything = [n for values in per_agent.values() for n in values]
    return {"source": "gateway ledgers of P1, P14 and P15",
            "ledger_files": len(list(Path(ledger_dir).glob("*.jsonl"))),
            "funnel": funnel,
            "qualifying_runs": len(qualifying),
            "min_runs_for_a_median": MIN_RUNS,
            "turns_after_a_served_documentation_request": (stats.quantiles(qualifying) if len(qualifying) >= MIN_RUNS
                                                           else {"n": len(qualifying)}),
            "band_of_guessed_turns": list(BAND),
            "every_run_with_a_fetch_like_call": {
                "what_it_measures": EVERY_RUN_MEASURES, "runs": len(everything),
                "turns_after_first_fetch": {OVERALL: stats.quantiles(everything)}
                | {agent: stats.quantiles(values) for agent, values in sorted(per_agent.items())}}}


def carried_turns() -> list[int]:
    """The T values M5 is priced at: 0 (a single cold request) and the band of guesses."""
    return [0, *BAND]


if __name__ == "__main__":
    found = summary()
    (factory_state() / "p10" / RESULT_FILE).write_text(json.dumps(found, indent=1))
    print(json.dumps(found, indent=1))
    print("priced at T =", carried_turns(), "(guesses, until a real-task phase measures documentation tasks)")
    sys.exit(0)
