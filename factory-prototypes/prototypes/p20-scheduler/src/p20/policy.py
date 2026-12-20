"""The scheduler's policy values (0109 to 0116): numbers and switches, never code. Every one is a guess until its
measurement says otherwise; the README says which."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

POLICY_FILE = Path(__file__).resolve().parents[2] / "policy.json"
SCHEMA = "factory.scheduler-policy/1"


@dataclass(frozen=True)
class SelfTestPolicy:
    after_switch: bool = True
    nightly_at_s: int | None = 7200  # seconds after midnight of the scheduler's clock; None: never
    on_empty_queue: bool = False
    interval_s: int = 86400
    cap_s: int = 1800


@dataclass(frozen=True)
class Policy:
    slots: int = 2
    pause_limit_s: int = 900
    hold_limit_s: int = 1800
    cell_wall_clock_s: int = 2700
    claim_ttl_s: int = 600
    claim_renew_s: int = 200
    work_fetch_s: int = 60
    sleep_gap_s: int = 60
    reminders_s: tuple[int, ...] = (14400, 86400)
    requeue_limit: int = 1
    rejections_before_parking: int = 2
    replans_before_giving_up: int = 3
    pending_tests_age_s: int = 1209600
    routine_notes_per_hour: int = 30
    self_test: SelfTestPolicy = field(default_factory=SelfTestPolicy)

    @classmethod
    def load(cls, path: Path = POLICY_FILE) -> "Policy":
        value = json.loads(path.read_text())
        if value.pop("schema", "") != SCHEMA:
            raise ValueError(f"{path} is not a {SCHEMA} file")
        value["reminders_s"] = tuple(value["reminders_s"])
        value["self_test"] = SelfTestPolicy(**value["self_test"])
        return cls(**value)

    def with_(self, **changes) -> "Policy":
        from dataclasses import replace
        return replace(self, **changes)


def reminder_times(first: float, cadence: tuple[int, ...], until: float) -> list[float]:
    """When reminders are due for an entry first sent at `first`: after each step of the cadence, the last step
    repeating, up to `until`. Computed from the record's time, so a machine that slept catches up from the records."""
    times, at, step = [], first, 0
    while cadence:
        at += cadence[min(step, len(cadence) - 1)]
        if at > until:
            break
        times.append(at)
        step += 1
    return times
