"""Workload profiles on the injected clock: what M1, M2 and M8 are read from (0112 point 7, 0116).

A profile is a cell-duration distribution, a number of slots and a load. Tasks arrive at random; at spaced random
moments an operator "opens the prompt" and the scheduler seeks a checkpoint with one strategy; when it is reached
(or the limit passes) the wait, the idle slot time and the spend thrown away are recorded and the factory goes on.
The scheduler, its states and its strategies are the real ones; the cells are `SimWorkers` and the work state is
`MemoryWork`.
"""

from __future__ import annotations

import math
import random
import statistics
from dataclasses import dataclass

from p20 import checkpoint as cp, states as st
from p20.clock import SimClock
from p20.policy import Policy, SelfTestPolicy
from p20.scheduler import HELD, Scheduler
from p20.workers import FOREVER, SimWorkers, Task
from p20.workstore import MemoryWork

# From P1's recorded real-agent cells (139 finished runs of Claude Code and OpenCode in docs/measurements/p1-containment):
# the spread of the logarithm of a cell's duration, and what a cell spent per second it ran. P1's cells lasted a median of
# 10.6 s, so every profile but `p1-recorded` has a synthetic scale; only the shape and the price are P1's.
P1_SIGMA, P1_MEDIAN_S, P1_USD_PER_CELL_S, P1_CELLS = 0.514, 10.2, 0.0020, 139
GATE_SHARE = 0.15  # a gate run as a share of the cell's median: a guess, P14's docs-tier runs are seconds
START = 1_800_000_000
NEVER = 10 ** 12
MEASURE_LIMIT_S = 4 * 3600  # in M1 the pause limit is lifted to this, so waits past 15 minutes are seen, not cut


@dataclass(frozen=True)
class Profile:
    name: str
    median_cell_s: float
    slots: int
    load: float  # offered work as a share of what the slots can do
    synthetic: bool = True
    sigma: float = P1_SIGMA

    @property
    def gate_s(self) -> float:
        return max(5.0, self.median_cell_s * GATE_SHARE)

    @property
    def mean_service_s(self) -> float:
        return self.median_cell_s * math.exp(self.sigma ** 2 / 2) + self.gate_s


def profiles() -> list[Profile]:
    found = [Profile("p1-recorded", P1_MEDIAN_S, slots, load, synthetic=False) for slots in (1, 2, 4) for load in (0.5, 0.9)]
    for minutes in (2, 10, 30, 60):
        for slots in (1, 2, 3, 4):
            for load in (0.5, 0.9):
                found.append(Profile(f"{minutes}-minute", minutes * 60.0, slots, load))
    return found


def sim_policy(profile: Profile, **changes) -> Policy:
    """Policy for a simulation of one machine: no fetching, no renewals (there is nobody to lose a claim to)."""
    base = Policy.load().with_(slots=profile.slots, work_fetch_s=NEVER, claim_renew_s=NEVER, claim_ttl_s=3600, cell_wall_clock_s=NEVER,
                               pause_limit_s=MEASURE_LIMIT_S, hold_limit_s=NEVER,
                               self_test=SelfTestPolicy(after_switch=False, nightly_at_s=None, on_empty_queue=False))
    return base.with_(**changes)


def task_arrivals(profile: Profile, rng: random.Random, start: float, until: float) -> list[tuple[float, Task]]:
    rate = profile.load * profile.slots / profile.mean_service_s
    at, found, n = start, [], 0
    while True:
        at += rng.expovariate(rate)
        if at >= until:
            return found
        n += 1
        found.append((at, Task(f"t{n}", cell_s=rng.lognormvariate(math.log(profile.median_cell_s), profile.sigma), gate_s=profile.gate_s,
                               usd_per_s=P1_USD_PER_CELL_S, arrived=at)))


def spread(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    ordered = sorted(values)

    def at(q: float) -> float:
        return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))], 1)
    return {"n": len(ordered), "median": round(statistics.median(ordered), 1), "p10": at(0.10), "p90": at(0.90), "max": round(ordered[-1], 1)}


def checkpoint_waits(profile: Profile, strategy: str, requests: int = 100, seed: int = 20, limit_s: float = 900.0) -> dict:
    """M1 and M2 for one profile and one strategy."""
    rng = random.Random(f"{seed}-{profile.name}-{profile.slots}-{profile.load}")  # the same workload for every strategy
    clock = SimClock(START)
    gap = max(6 * profile.mean_service_s, 600.0)
    warm = 5 * profile.mean_service_s
    asks = [START + warm + (k + rng.random()) * gap for k in range(requests)]
    until = asks[-1] + MEASURE_LIMIT_S + gap
    scheduler = Scheduler("sim", "sim", sim_policy(profile), clock, SimWorkers(clock), MemoryWork(clock))
    arrivals = [(at, (lambda task: lambda s: s.submit([task]))(task)) for at, task in task_arrivals(profile, rng, START, until)]
    arrivals += [(at, lambda s, strategy=strategy: s.seek(strategy)) for at in asks]
    arrivals.sort(key=lambda a: a[0])
    while arrivals or scheduler.next_time() != FOREVER:
        while arrivals and arrivals[0][0] <= clock.now():
            arrivals.pop(0)[1](scheduler)
        scheduler.tick()
        if scheduler.book.machine == st.HELD:
            scheduler.release()  # M1 stops at the checkpoint; what the operator does there is M3
            scheduler.tick()
        soonest = min(scheduler.next_time(), arrivals[0][0] if arrivals else FOREVER)
        if soonest > until:
            break
        clock.wait_until(soonest)
    found = scheduler.searches
    reached = [s for s in found if s.outcome == HELD]
    waits = [s.wait_s for s in reached] + [MEASURE_LIMIT_S for s in found if s.outcome != HELD]
    return {"profile": profile.name, "synthetic": profile.synthetic, "median_cell_s": profile.median_cell_s, "slots": profile.slots,
            "load": profile.load, "strategy": strategy, "requests": len(found), "reached": len(reached),
            "wait_s": spread(waits), "share_under_limit": round(sum(w < limit_s for w in waits) / max(1, len(waits)), 3),
            "share_at_once": round(sum(w == 0 for w in waits) / max(1, len(waits)), 3),
            "idle_slot_min": spread([s.idle_slot_s / 60 for s in found]),
            "discarded_usd": spread([s.discarded_usd for s in found]), "discarded_cell_min": spread([s.discarded_cell_s / 60 for s in found]),
            "busy_at_start": spread([float(s.busy_at_start) for s in found]), "tasks_done": len(scheduler.done)}


class SimOps:
    """A machine whose self-test takes a fixed time on the injected clock (M8)."""

    def __init__(self, clock: SimClock, self_test_s: float):
        self.clock, self.self_test_s = clock, self_test_s

    def release(self) -> str:
        return "0" * 64

    def open_requests(self) -> list[dict]:
        return []

    def request_outcome(self, request: str) -> str:
        return "lapsed"

    def self_test(self, reason: str) -> dict:
        self.clock.advance(self.self_test_s)
        return {"passed": True, "wall_s": self.self_test_s, "readings": {}}


def self_test_delay(profile: Profile, choice: str, self_test_s: float, days: int = 3, seed: int = 8, work_hours: tuple[int, int] = (8, 18)) -> dict:
    """M8: what one scheduling choice for the self-test adds to queued work, against the same workload with no self-test.
    Work arrives during `work_hours` of the scheduler's day only, so that "idle time" exists."""
    day = 86400
    start = START // day * day

    def run(rule: SelfTestPolicy | None) -> Scheduler:
        rng = random.Random(f"{seed}-{profile.name}-{profile.slots}-{profile.load}")
        clock = SimClock(start)
        policy = sim_policy(profile, pause_limit_s=NEVER, self_test=rule or SelfTestPolicy(False, None, False))
        scheduler = Scheduler("sim", "sim", policy, clock, SimWorkers(clock), MemoryWork(clock), ops=SimOps(clock, self_test_s) if rule else None)
        arrivals = []
        for d in range(days):
            for at, task in task_arrivals(profile, rng, start + d * day + work_hours[0] * 3600, start + d * day + work_hours[1] * 3600):
                task.id = f"d{d}{task.id}"
                arrivals.append((at, (lambda task: lambda s: s.submit([task]))(task)))
        scheduler.run(start + days * day, arrivals)
        return scheduler
    rules = {"nightly": SelfTestPolicy(False, 2 * 3600, False), "midday": SelfTestPolicy(False, 13 * 3600, False),
             "empty-queue": SelfTestPolicy(False, None, True, interval_s=day // 2)}
    base, with_test = run(None), run(rules[choice])
    finished = {t.id: t.finished - t.arrived for t in base.done}
    delays = [(t.finished - t.arrived) - finished[t.id] for t in with_test.done if t.id in finished]
    held = [s for s in with_test.searches if s.reason.startswith("self-test")]
    return {"profile": profile.name, "slots": profile.slots, "load": profile.load, "choice": choice, "self_test_s": self_test_s,
            "self_tests": len(with_test.self_tests), "drain_wait_s": spread([s.wait_s for s in held]),
            "hold_s": spread([s.wait_s + self_test_s for s in held]), "tasks": len(delays),
            "tasks_delayed": sum(d > 1 for d in delays), "delay_s": spread([d for d in delays if d > 1]),
            "delay_added_total_min": round(sum(max(0.0, d) for d in delays) / 60, 1)}
