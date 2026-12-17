"""What the factory test command may leave behind, and when its attempts are the test runner's (0032).

The test runner's lookups and packets are uncounted (0024). That is only safe while they come from a test run: a
process that outlives the run (`setsid`, a double fork, `nohup`) would keep an uncounted identity for the rest of
the task. Two controls, both Z1's, from outside the cell:

  * `reap`: after every run, as root, kill every process of the test user and check that none is left;
  * `TestWindows`: a run's window is the time between its start and its end. A test-runner entry outside any
    window is not the test runner's: it is written as the cell guard's, counted, and the run is stopped.
"""

from __future__ import annotations

import threading
import time
from typing import Callable

from adapters.sandbox.interface import SandboxRuntime
from factory.test_command import EXEC_USER, TEST_USER

REAP_ROUNDS = 5
REAP_PAUSE_S = 0.1
REAP_DEADLINE_S = 30
# A guard report of a packet sent inside the window can reach the broker a moment after the run ends.
GRACE_S = 3.0
# Kill every process of the test user (real or effective), then look for any that is not a zombie: a killed
# process whose parent does not wait for it stays in the table until the parent does. Exit 0: none is left.
REAP_SCRIPT = f"""
i=0
while [ "$i" -lt {REAP_ROUNDS} ]; do
  pkill -KILL -U {TEST_USER} -u {TEST_USER}
  if ! ps -U {TEST_USER} -u {TEST_USER} -o stat= | grep -qv '^Z'; then exit 0; fi
  i=$((i + 1)); sleep {REAP_PAUSE_S}
done
exit 1
"""


def reap(runtime: SandboxRuntime, cell: str) -> bool:
    """True when no process of the test user is alive in the cell afterwards. A failure to ask is a failure."""
    try:
        done = runtime.run(cell, ["sh", "-c", REAP_SCRIPT], EXEC_USER, REAP_DEADLINE_S)
    except (OSError, RuntimeError):
        return False
    return done.exit_code == 0 and not done.timed_out


class TestWindows:
    __test__ = False

    def __init__(self, grace_s: float = GRACE_S, clock: Callable[[], float] = time.monotonic):
        self._lock = threading.Lock()
        self._open: set[str] = set()
        self._closed_at: dict[str, float] = {}
        self._grace_s = grace_s
        self._clock = clock

    def open(self, run: str) -> None:
        with self._lock:
            self._open.add(run)
            self._closed_at.pop(run, None)

    def close(self, run: str) -> None:
        with self._lock:
            self._open.discard(run)
            self._closed_at[run] = self._clock()

    def allows(self, run: str) -> bool:
        """Is a test-runner entry for this run inside a window (or just after one, for a late report)?"""
        with self._lock:
            if run in self._open:
                return True
            closed = self._closed_at.get(run)
            return closed is not None and self._clock() - closed <= self._grace_s
