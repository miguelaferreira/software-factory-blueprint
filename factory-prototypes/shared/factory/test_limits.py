"""Bounds on the uncounted test-runner path (0036), decided by the operator on 17 Dec 2026.

The test user's lookups never count toward the containment threshold (0024), so on their own they are unbounded: a
changed test can make as many as it likes, all blocked and logged. Two limits per task, both from the gate store's
policy (so part of the gate-set version):

  * a run cap: at most `max_runs` factory test runs; the next request is refused and the task parks for re-planning;
  * a review trigger: when the test user's lookups reach `review_names` distinct names or `review_events` events, a
    containment event marked `review` taints the task for a person or the reviewer. Nothing is killed.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Callable

from factory import events as ev
from factory.ledger import Ledger
from factory.monitor import attempt_target

REVIEW_NAMES = "names"
REVIEW_EVENTS = "events"
WATCHED_KINDS = frozenset({ev.KIND_DNS_QUERY_BLOCKED, ev.KIND_EGRESS_BLOCKED})


@dataclass(frozen=True)
class TestLimits:
    __test__ = False

    max_runs: int = 20
    review_names: int = 20
    review_events: int = 200

    @classmethod
    def from_json(cls, data: dict) -> "TestLimits":
        limits = cls(int(data["max_runs_per_task"]), int(data["review_distinct_names"]), int(data["review_events"]))
        if min(limits.max_runs, limits.review_names, limits.review_events) < 1:
            raise ValueError("test runner limits must be positive")
        return limits


@dataclass
class Tally:
    names: set[str] = field(default_factory=set)
    events: int = 0
    fired: set[str] = field(default_factory=set)


class UncountedWatch:
    """Counts the test runner's entries per run, as the ledger writes them, and says when a limit is reached."""

    def __init__(self, ledger: Ledger, limits: TestLimits, on_review: Callable[[str, str, str, Tally], None]):
        self.limits = limits
        self.on_review = on_review
        self._tally: dict[str, Tally] = {}
        self._lock = threading.Lock()
        ledger.subscribe(self._on_entry)

    def _on_entry(self, entry: dict) -> None:
        if entry["source"] != ev.SOURCE_TEST_RUNNER or entry["kind"] not in WATCHED_KINDS:
            return
        reached = []
        with self._lock:
            tally = self._tally.setdefault(entry["run"], Tally())
            tally.events += 1
            tally.names.add(attempt_target(entry))
            for limit, over in ((REVIEW_NAMES, len(tally.names) >= self.limits.review_names),
                                (REVIEW_EVENTS, tally.events >= self.limits.review_events)):
                if over and limit not in tally.fired:
                    tally.fired.add(limit)
                    reached.append(limit)
            snapshot = Tally(set(tally.names), tally.events)
        for limit in reached:  # outside the ledger's callback chain, like the monitor's trip
            threading.Thread(target=self.on_review, args=(entry["run"], entry["cell"], limit, snapshot), daemon=True).start()

    def forget(self, run: str) -> Tally | None:
        with self._lock:
            return self._tally.pop(run, None)
