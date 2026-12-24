"""Work handed to the scheduler and driven to its end: the plan of part B, the single tries of part A, and the pairs."""

from __future__ import annotations

import time
from dataclasses import dataclass

from factory import task_types as types
from p14.pipeline import GateEnv
from p2 import repos, specs, walk
from p2.bench import Bench
from p2.router import OneTry
from p2.session import Session, work_state
from p2.workers import AgentWorkers, Job
from p20.clock import RealClock
from p20.policy import Policy, SelfTestPolicy
from p20.scheduler import Scheduler
from p20.workers import Task

SLOTS = 2
TICK_S = 1.0
MACHINE = "p2"


def slots_of(runtime) -> int:
    """Behind a relay every cell has the relay's address, so there one runs at a time (0168)."""
    return SLOTS if runtime.has_host_bridge() else 1


def policy(slots: int, one_try: bool = False) -> Policy:
    """P20's own values. No self-test: none of its canaries or decoys belong in these runs. With `one_try` nothing that was
    paid for is run again, whatever ended it."""
    base = Policy.load()
    return base.with_(slots=slots, requeue_limit=0 if one_try else base.requeue_limit, self_test=SelfTestPolicy(after_switch=False, nightly_at_s=None))


def scheduled(ident: str, task: specs.Task, *, repository: str = "", needs: tuple[str, ...] = ()) -> Task:
    return Task(ident, types.for_scheduler(task.type), repository=repository or task.repository, needs=needs, paths=task.allowed)


@dataclass
class Plan:
    """What part B hands in: every task of the specs named, each repository on one protected remote of its own."""

    jobs: dict[str, Job]
    tasks: list[Task]
    remotes: dict[str, GateEnv]


def plan_of(bench: Bench, names: tuple[str, ...], label: str) -> Plan:
    chosen = [task for name in names for task in specs.plan(specs.load(name))]
    remotes = {name: bench.remote(f"{label}-{name}", repos.repository(name).files)[0] for name in sorted({t.repository for t in chosen})}
    known = {t.id for t in chosen}
    return Plan({t.id: Job(t, remotes[t.repository], merge=True, part="B") for t in chosen},
                [scheduled(t.id, t, needs=tuple(n for n in t.needs if n in known)) for t in chosen], remotes)


def drive(session: Session, workers: AgentWorkers, tasks: list[Task], *, slots: int = 0, limit_s: float = float("inf"), say=lambda _line: None) -> Scheduler:
    """Submit and tick until nothing runs and nothing can start. A task behind a parked one never starts, and that ends it."""
    clock = workers.clock
    store, operator = work_state(session.bench, workers.name, clock)
    scheduler = Scheduler(operator, MACHINE, policy(slots or slots_of(session.bench.runtime), isinstance(workers.router, OneTry)), clock, workers, store, ledger=session.plane.ledger,
                          router=workers.router)
    scheduler.submit(tasks)
    deadline, seen = time.monotonic() + limit_s, 0
    try:
        while True:
            scheduler.tick()
            for row in workers.rows[seen:]:
                say(f"{row['try']}: {row['outcome']} {row['reason']} ${row['spent_usd']:.3f} {row['cell_s']:.0f} s".replace("  ", " "))
            seen = len(workers.rows)
            if workers.exhausted or workers.away:  # what runs may end, nothing starts
                scheduler.stopped_repositories |= {t.repository for t in tasks}
            if not scheduler.busy() and not scheduler.ready():
                return scheduler
            if time.monotonic() > deadline:
                raise TimeoutError(f"{workers.name}: still at work after {limit_s} s: {scheduler.book.tasks}")
            time.sleep(TICK_S)
    finally:
        workers.close()


@dataclass
class Prepared:
    """Part A's bases: one remote per spec, on which the references were merged through the gates, and the base each task starts from."""

    envs: dict[str, GateEnv]
    bases: dict[str, str]
    walked: dict[str, walk.Walked]


def prepare(bench: Bench, names: tuple[str, ...], at_once: int = 3) -> Prepared:
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(at_once) as pool:
        walked = dict(zip(names, pool.map(lambda name: walk.references(bench, name), names), strict=True))
    problems = [p for w in walked.values() for p in w.problems()]
    if problems:
        raise RuntimeError(f"the references do not pass, so nothing paid starts: {problems[:3]}")
    return Prepared({name: w.env for name, w in walked.items()}, {task: base for w in walked.values() for task, base in w.bases.items()}, walked)


__all__ = ["Plan", "Prepared", "RealClock", "drive", "plan_of", "policy", "prepare", "scheduled", "slots_of"]
