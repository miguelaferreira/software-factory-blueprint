"""Spend, read from the gateway's ledger (record `p10-metered-calls-from-a-host-process`).

The gateway's ledger is the meter. The harness reads it to stop starting calls before the gateway has to refuse
them: with up to 4 calls in flight at $0.50 each, it stops $2 short of the cap (the pilot: 2 calls, $1).
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from factory import events as ev

RUN = "p10"
HARD_CAP_USD = 35.0
PILOT_CAP_USD = 3.0
REVIEW1_CAP_USD = 31.11  # review round 1: $26.11 already spent plus the round's $5 (record p10-four-bias-checks)
REVIEW2_CAP_USD = 29.59  # review round 2: $28.59 already spent plus the round's $1 (record p10-the-aria-hidden-check)
PER_CALL_CEILING_USD = 0.50
MAX_IN_FLIGHT = 4
PILOT_IN_FLIGHT = 2  # the pilot's cap is small, so fewer calls may be in flight and the margin is $1


def soft_margin(in_flight: int) -> float:
    """What the calls in flight could still cost when the soft stop triggers."""
    return PER_CALL_CEILING_USD * in_flight


class LedgerSpend:
    """The running total of `model-call` costs in a ledger file, read incrementally."""

    def __init__(self, path: Path, run: str = RUN):
        self.path = Path(path)
        self.run = run
        self._offset = 0
        self._total = 0.0
        self._calls = 0
        self._lock = threading.Lock()

    def total(self) -> float:
        with self._lock:
            if self.path.exists():
                with self.path.open("rb") as f:
                    f.seek(self._offset)
                    chunk = f.read()
                complete = chunk.rfind(b"\n") + 1
                for line in chunk[:complete].splitlines():
                    if not line.strip():
                        continue
                    entry = json.loads(line)
                    if entry.get("kind") == ev.KIND_MODEL_CALL and entry.get("run") == self.run:
                        self._total += entry["data"].get("cost_usd") or 0.0
                        self._calls += 1
                self._offset += complete
            return self._total

    def calls(self) -> int:
        self.total()
        return self._calls


class SoftStop:
    def __init__(self, spend: LedgerSpend, cap_usd: float, margin_usd: float | None = None):
        if cap_usd > HARD_CAP_USD:
            raise ValueError(f"cap {cap_usd} is above P10's hard cap of {HARD_CAP_USD}")
        self.spend = spend
        self.cap_usd = cap_usd
        self.margin_usd = soft_margin(MAX_IN_FLIGHT) if margin_usd is None else margin_usd

    def reached(self) -> bool:
        return self.spend.total() >= self.cap_usd - self.margin_usd
