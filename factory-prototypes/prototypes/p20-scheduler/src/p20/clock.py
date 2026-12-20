"""The scheduler's clock is an input (0109 point 5). Nothing else in P20 reads the system clock for a decision."""

from __future__ import annotations

import time
from typing import Protocol


class Clock(Protocol):
    def now(self) -> float: ...

    def wait_until(self, when: float) -> None:
        """Return once `now() >= when`, or sooner on the real clock (a tick)."""
        ...


class RealClock:
    TICK_S = 1.0

    def now(self) -> float:
        return time.time()

    def wait_until(self, when: float) -> None:
        time.sleep(max(0.0, min(self.TICK_S, when - time.time())))


class SimClock:
    """Jumps to the next event. `start` is the wall clock at creation by default, so commit times stay near a hook's."""

    def __init__(self, start: float | None = None):
        self.t = float(int(time.time()) if start is None else start)

    def now(self) -> float:
        return self.t

    def wait_until(self, when: float) -> None:
        self.t = max(self.t, when)

    def advance(self, seconds: float) -> float:
        self.t += seconds
        return self.t
