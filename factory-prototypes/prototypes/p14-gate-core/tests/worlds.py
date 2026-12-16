"""A seeded, protected remote and a gate environment without a sandbox: what the host-only tests run against."""

import subprocess

from adapters.static_analysis.python_ruff_mypy.adapter import PythonRuffMypy
from factory.ledger import Ledger
from p14 import fixture
from p14.merge import MergeIdentity
from p14.pipeline import GateEnv
from p14.store import SOURCE_STORE, GateStore


def make_world(tmp_path):
    """A seeded, protected remote, the gate runner's clone of it, and a gate environment with no sandbox."""
    identity = MergeIdentity(tmp_path / "keys").ensure()
    store = GateStore.install(SOURCE_STORE, tmp_path / "gate-store")
    remote, base = fixture.seed(tmp_path, identity=identity)
    repo = tmp_path / "gate.git"
    subprocess.run(["git", "clone", "-q", "--bare", remote.url, str(repo)], check=True)
    env = GateEnv(runtime=None, gate_image="", store=store, analyzer=PythonRuffMypy(), repo=repo, remote=remote,
                  identity=identity, ledger=Ledger(tmp_path / "ledger.jsonl"), state_dir=tmp_path / "state", run="unit")
    env.base = base
    return env
