"""Gates without a control plane: a confirmed test release, its store, the environments and remotes of their own.

It holds no port and starts no agent cell, so it can run beside another prototype's cells. The free checks, the
held-out examples and the gate phase of the workers all judge through it.
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path

from adapters.sandbox.interface import SandboxRuntime
from factory.ledger import Ledger
from p14 import fixture
from p14.gatecell import ensure_gate_image
from p14.merge import MergeIdentity
from p14.pipeline import GateEnv
from p14.store import GateStore
from p15 import envs
from p18 import apply as confirmation, build
from p2 import repos


@dataclass
class Bench:
    runtime: SandboxRuntime
    gate_image: str
    state: object
    store: GateStore
    identity: MergeIdentity
    environments: envs.Environments
    ledger: Ledger
    root: Path = repos.STATE
    made: list[Path] = field(default_factory=list)

    @classmethod
    def open(cls, runtime: SandboxRuntime, label: str, ledger: Ledger | None = None) -> "Bench":
        runtime.ensure_ready()
        image = ensure_gate_image(runtime)[0]
        name = f"{time.strftime('%Y%m%dT%H%M%S')}-{label}-{runtime.name}-{secrets.token_hex(3)}"
        state = fixture.test_support().TestFactoryState.seed(repos.STATE / "factory-states" / name, build.tree())
        store = confirmation.install(state.flow, repos.STATE / "gate-stores" / name)
        return cls(runtime, image, state, store, MergeIdentity(repos.STATE / "keys").ensure(),
                   envs.Environments(runtime, image, repos.STATE / "environments"), ledger or Ledger(repos.STATE / "ledgers" / f"{name}.jsonl"))

    def remote(self, name: str, files: dict[str, bytes]) -> tuple[GateEnv, str]:
        """A protected remote holding `files`, the gate runner's clone of it, and the base commit."""
        root = self.root / "remotes" / f"{name}-{secrets.token_hex(3)}"
        root.mkdir(parents=True)
        self.made.append(root)
        remote, base = repos.seed(root, files, self.identity, self.state.pin)
        env = GateEnv(runtime=self.runtime, gate_image=self.gate_image, store=self.store, environments=self.environments,
                      repo=repos.clone(remote, root / "gate.git"), remote=remote, identity=self.identity, ledger=self.ledger,
                      state_dir=root / "state", run=f"gate-{name}", cache_dir=self.root / "base-runs")
        return env, base
