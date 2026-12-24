"""Held-out examples in a gate cell: labels for M9, never a gate and never shown to an agent (0166)."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

from adapters.environment.interface import ENV_MOUNT
from p14.pipeline import GateEnv, resolve
from p15 import collect, envs
from p15.suite import Suite
from p2 import repos

GATE = "held-out"


class HeldOutNotRun(RuntimeError):
    """The cell gave no trustworthy answer, which is not the same as a wrong answer."""


@dataclass(frozen=True)
class Answers:
    passed: tuple[str, ...]
    failed: tuple[str, ...]


def run(env: GateEnv, repository: str, files: dict[str, bytes], held_out: dict[str, bytes]) -> Answers:
    """Which of the held-out examples hold for `files`. Only the held-out files run, in one cell without a network. A file
    that does not load, because the work lacks what it imports, fails every example in it."""
    eco = env.ecosystem(repository)
    tree = files | held_out
    text = repos.Repository(repository, eco.name, "", tree).text()
    resolved = resolve(env, eco, repository, text)
    if resolved.repository is None:
        raise HeldOutNotRun(f"no environment: {resolved}")
    suite = Suite(env.runtime, env.gate_image, eco, env.store.policy, envs.mounts(resolved.repository, eco.builder, ENV_MOUNT))
    with tempfile.TemporaryDirectory(dir=env.state_dir.parent) as folder:
        work = Path(folder) / "tree"
        repos.write_files(work, tree)
        done, _cell = suite.collect({name: text[name] for name in held_out}, work, GATE, shadow=False)
    if done.violations or done.incomplete or done.manifest_problems or not done.outcomes or \
            any(o.o == collect.SKIP for o in done.outcomes.values()):
        raise HeldOutNotRun(f"{done.violations} {done.incomplete} {done.manifest_problems}")
    return Answers(tuple(sorted(i for i, o in done.outcomes.items() if o.passed)), tuple(sorted(i for i, o in done.outcomes.items() if not o.passed)))
