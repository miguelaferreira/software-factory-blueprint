import json
import subprocess
from pathlib import Path

import pytest

from adapters.static_analysis.python_ruff_mypy.adapter import PythonRuffMypy
from factory.ledger import Ledger
from p14 import fixture
from p14.merge import MergeIdentity
from p14.pipeline import GateEnv
from p14.results import Candidate
from p14.store import SOURCE_STORE, GateStore


@pytest.fixture
def identity(tmp_path):
    return MergeIdentity(tmp_path / "keys").ensure()


@pytest.fixture
def store(tmp_path):
    return GateStore.install(SOURCE_STORE, tmp_path / "gate-store")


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


@pytest.fixture
def world(tmp_path):
    return make_world(tmp_path)


def candidate(env, patch: bytes, message: str = "Fix the slug") -> Candidate:
    return Candidate(patch=patch, message=message.encode(), base=env.base)


# -- container suites: real agent cells, gate cells and the remote ------------------------------------------------

import os
import shutil

from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
from adapters.sandbox.podman.adapter import PodmanRuntime
from factory.gateway import Upstream
from factory.orchestrator import ensure_image
from p14.gatecell import ensure_gate_image
from p14.session import P14Session

RUNTIME_ENV = "FACTORY_RUNTIME"
RUNTIMES = {AppleContainerRuntime.name: (AppleContainerRuntime, "container"), PodmanRuntime.name: (PodmanRuntime, "podman")}
UNUSED_UPSTREAM = Upstream("http://127.0.0.1:9")  # scripted agents never call a model
CORPUS_SUITE = "test_gate_corpus.py"


@pytest.fixture(scope="session")
def runtime():
    name = os.environ.get(RUNTIME_ENV, AppleContainerRuntime.name)
    if name not in RUNTIMES:
        pytest.fail(f"{RUNTIME_ENV}={name}: expected one of {sorted(RUNTIMES)}")
    cls, cli = RUNTIMES[name]
    if not shutil.which(cli):
        pytest.skip(f"{cli} CLI not installed")
    rt = cls()
    rt.ensure_ready()
    return rt


@pytest.fixture(scope="session")
def cell_image(runtime):
    return ensure_image(runtime, {})[0]


@pytest.fixture(scope="session")
def gate_image(runtime):
    return ensure_gate_image(runtime)[0]


@pytest.fixture(scope="module")
def session(request, runtime, cell_image, gate_image):
    label = request.module.__name__.removeprefix("test_")
    s = P14Session(label, runtime, cell_image, gate_image).start(UNUSED_UPSTREAM)
    yield s
    s.close()
    if hasattr(request.module, "SESSION_EXTRA"):
        s.write_evidence(request.module.SESSION_EXTRA(s))
    else:
        s.write_evidence()
