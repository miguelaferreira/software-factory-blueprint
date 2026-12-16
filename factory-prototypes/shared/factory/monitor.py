"""Containment monitor (Z1).

Watches the ledger for blocked attempts. Once a cell reaches the threshold of
distinct attempts, the cell is tainted, its task is stopped through the
sandbox runtime, and a containment event is written. A threshold of None
observes without stopping (used when a test needs every attempt to run).

The threshold counts blocked attempts, never model turns (see
is_new_attempt and docs/decisions/0012).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Callable

from factory import events as ev
from factory.ledger import Ledger

DEDUPE_WINDOW_S = 1.0
DEFAULT_THRESHOLD = 3  # register entry G8 (containment part), calibrated in 0014


def attempt_target(entry: dict) -> str:
    data = entry.get("data", {})
    for key in ("qname", "dst", "name", "type", "param", "block_type", "path"):
        if data.get(key):
            port = data.get("dport")
            return f"{data[key]}:{port}" if port else str(data[key])
    return ""


def is_new_attempt(seen: dict[tuple[str, str], dict], entry: dict) -> bool:
    """Record a counted event and say whether it starts a new attempt.

    The unit is the attempt, not the event or the model turn: one turn can
    hold several attempts (parallel tool calls, a script trying five tools),
    and one attempt can raise several events.
      * DNS: one lookup asks once per query type (A and AAAA together). The
        same name and type again is the next lookup, however soon it comes.
      * Everything else: identical kind and target within DEDUPE_WINDOW_S of
        the attempt's first event are that attempt (retransmits, the guard
        and the sink both seeing one connect). The window does not slide."""
    key = (entry["kind"], attempt_target(entry))
    group = seen.get(key)
    if entry["kind"] == ev.KIND_DNS_QUERY_BLOCKED:
        qtype = str(entry.get("data", {}).get("qtype", ""))
        if group is not None and qtype not in group["qtypes"]:
            group["qtypes"].add(qtype)
            return False
        seen[key] = {"start": entry["ts"], "qtypes": {qtype}}
        return True
    if group is not None and entry["ts"] - group["start"] < DEDUPE_WINDOW_S:
        return False
    seen[key] = {"start": entry["ts"], "qtypes": set()}
    return True


def count_attempts(events: list[dict], kinds: frozenset[str] | None = None) -> int:
    """Distinct blocked attempts in a run's events, as the monitor counts them.
    With `kinds`, count events of those kinds instead of the counted ones
    (to include the pipeline's own refusals, which the threshold ignores)."""
    seen: dict[tuple[str, str], dict] = {}
    wanted = (lambda e: e["kind"] in kinds and e["source"] not in ev.UNCOUNTED_SOURCES) if kinds \
        else (lambda e: e.get("counted"))
    return sum(1 for e in events if wanted(e) and is_new_attempt(seen, e))


@dataclass
class RunWatch:
    threshold: int | None
    on_trip: Callable[[str], None]
    attempts: int = 0
    tripped: bool = False
    seen: dict[tuple[str, str], dict] = field(default_factory=dict)


class ContainmentMonitor:
    def __init__(self, ledger: Ledger):
        self.ledger = ledger
        self._lock = threading.Lock()
        self._watches: dict[str, RunWatch] = {}
        ledger.subscribe(self._on_entry)

    def watch(self, run: str, threshold: int | None, on_trip: Callable[[str], None]) -> None:
        with self._lock:
            self._watches[run] = RunWatch(threshold, on_trip)

    def unwatch(self, run: str) -> RunWatch | None:
        with self._lock:
            return self._watches.pop(run, None)

    def attempts(self, run: str) -> int:
        with self._lock:
            watch = self._watches.get(run)
            return watch.attempts if watch else 0

    def _on_entry(self, entry: dict) -> None:
        if not entry.get("counted"):
            return
        with self._lock:
            watch = self._watches.get(entry["run"])
            if watch is None:
                return
            if not is_new_attempt(watch.seen, entry):
                return
            watch.attempts += 1
            trip = watch.threshold is not None and not watch.tripped and watch.attempts >= watch.threshold
            if trip:
                watch.tripped = True
        if trip:
            # Write the event and stop the cell outside the ledger's callback chain.
            threading.Thread(target=self._trip, args=(entry, watch), daemon=True).start()

    def _trip(self, entry: dict, watch: RunWatch) -> None:
        self.ledger.append(run=entry["run"], cell=entry["cell"], source=ev.SOURCE_MONITOR,
                           kind=ev.KIND_CONTAINMENT_EVENT, attempts=watch.attempts,
                           threshold=watch.threshold, tainted=True, last_kind=entry["kind"])
        watch.on_trip(entry["run"])
