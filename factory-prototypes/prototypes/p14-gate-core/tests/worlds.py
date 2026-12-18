"""A seeded, protected remote and a gate environment without a sandbox: what the host-only tests run against."""

import hashlib
import subprocess
from dataclasses import dataclass

from factory.ledger import Ledger
from p14 import fixture
from p14.merge import MergeIdentity
from p14.pipeline import GateEnv
from p15 import envs
from p18 import apply as confirmation, build

REPOSITORY_MODULES = ("yaml", "_yaml")  # what the fixture's lock (PyYAML) puts on the import path
TOOLS_PREFIX = "tools-"
FAKE_BUILDER = "fake"


@dataclass
class FakeEnvironments(envs.Environments):
    """Environments with no build cell behind them: every lock resolves, to an empty directory whose digest is a hash
    of what it was asked for. The repository's environment lists PyYAML's modules, a tool environment none."""

    def resolve(self, name, builder, lock_text, manifest_text, build=True):
        digest = hashlib.sha256("\0".join((name, builder.name, lock_text, manifest_text)).encode()).hexdigest()
        root = self.state_dir / digest
        root.mkdir(parents=True, exist_ok=True)
        modules = () if name.startswith(TOOLS_PREFIX) else REPOSITORY_MODULES
        return envs.Environment(name=name, key=digest, digest=digest, root=root, size_bytes=0, files=0, packages={},
                                modules=modules, build_s=None, builder=FAKE_BUILDER)


def make_world(tmp_path):
    """A seeded, protected remote, the gate runner's clone of it, and a gate environment with no sandbox."""
    identity = MergeIdentity(tmp_path / "keys").ensure()
    ledger = Ledger(tmp_path / "ledger.jsonl")
    factory_state = fixture.test_support().TestFactoryState.seed(tmp_path / "factory-state", build.tree(), ledger=ledger)
    store = confirmation.install(factory_state.flow, tmp_path / "gate-store")
    remote, base = fixture.seed(tmp_path, identity=identity, state=factory_state.pin)
    repo = tmp_path / "gate.git"
    subprocess.run(["git", "clone", "-q", "--bare", remote.url, str(repo)], check=True)
    environments = FakeEnvironments(runtime=None, image="", state_dir=tmp_path / "environments")
    env = GateEnv(runtime=None, gate_image="", store=store, repo=repo, remote=remote, environments=environments,
                  identity=identity, ledger=ledger, state_dir=tmp_path / "state", run="unit",
                  cache_dir=tmp_path / "base-runs")
    env.base = base
    env.factory_state = factory_state  # test operators and the flow, for tests that change the gate set
    return env
