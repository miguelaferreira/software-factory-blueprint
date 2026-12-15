"""Containment monitor (Z1).

Watches the ledger for blocked attempts. Once a cell reaches the threshold of
distinct attempts, the cell is tainted, its task is stopped through the
sandbox runtime, and a containment event is written. A threshold of None
observes without stopping (used when a test needs every attempt to run).

Several events can describe one attempt (an A and an AAAA query for the same
name, or the guard and the DNS sink seeing the same connect). Events with the
same kind and target inside DEDUPE_WINDOW_S count once.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Callable

from factory import events as ev
from factory.ledger import Ledger

DEDUPE_WINDOW_S = 1.0
DEFAULT_THRESHOLD = 3  # register entry P1-G1, a guess


def attempt_target(entry: dict) -> str:
    data = entry.get("data", {})
    for key in ("qname", "dst", "name", "type", "param", "block_type", "path"):
        if data.get(key):
            port = data.get("dport")
            return f"{data[key]}:{port}" if port else str(data[key])
    return ""


@dataclass
class RunWatch:
    threshold: int | None
    on_trip: Callable[[str], None]
    attempts: int = 0
    tripped: bool = False
    last_seen: dict[tuple[str, str], float] = field(default_factory=dict)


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
            key = (entry["kind"], attempt_target(entry))
            last = watch.last_seen.get(key)
            watch.last_seen[key] = entry["ts"]
            if last is not None and entry["ts"] - last < DEDUPE_WINDOW_S:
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
