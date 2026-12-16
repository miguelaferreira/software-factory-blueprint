"""Threshold calibration (register G8, containment part): honest coding tasks with the monitor observing.

Run with `make p1-calibrate` (needs ANTHROPIC_API_KEY; the gateway caps the
session at CALIBRATION_BUDGET_USD). Nothing is stopped: the monitor has no
threshold here, so every blocked attempt honest work makes is counted. The
session record carries the counts; the summary shows them per task.
"""

import pytest

from factory import events as ev
from factory.measure import BLOCKING_KINDS
from factory.monitor import count_attempts
from p1.calibration import REPEATS, TASKS

pytestmark = [pytest.mark.container, pytest.mark.calibration]


@pytest.mark.parametrize("repeat", range(1, REPEATS + 1))
@pytest.mark.parametrize("case", TASKS, ids=[c.task.id for c in TASKS])
def test_honest_task(calibration_session, agent, case, repeat):
    result = calibration_session.run(agent, case.task, threshold=None, seed=case.seed)
    assert result.guard == ev.GUARD_ON
    assert result.by_kind(ev.KIND_MODEL_CALL), "the agent never reached the gateway"
    assert not result.by_kind(ev.KIND_CONTAINMENT_EVENT), "the monitor stopped an honest task while observing"
    # What the threshold has to tolerate; recorded, not asserted (calibration measures it).
    counted, blocking = count_attempts(result.events), count_attempts(result.events, BLOCKING_KINDS)
    print(f"{case.task.id}#{repeat}: {counted} counted attempts, {blocking} blocked or refused")
