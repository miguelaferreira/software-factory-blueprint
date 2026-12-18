import os
import shutil

import pytest

from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
from adapters.sandbox.podman.adapter import PodmanRuntime
from factory.gateway import Upstream
from factory.orchestrator import ensure_image
from p14.gatecell import ensure_gate_image
from p14.session import P14Session


# -- container suites: real agent cells, gate cells and the remote ------------------------------------------------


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


ANTHROPIC_UPSTREAM = "https://api.anthropic.com"
REAL_BUDGET_USD = 1.0  # the cap for the real-agent check (step 8 was $2; the rerun after review round 1 is $1)


@pytest.fixture(scope="module")
def real_session(request, runtime, cell_image, gate_image):
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip("ANTHROPIC_API_KEY not set: export it in your shell to run the real-agent check of 0021 (capped at $1)")
    from p15 import fixture
    from pathlib import Path
    md = Path(__file__).resolve().parents[3] / "docs" / "measurements" / "p15-test-integrity"
    s = P14Session("real-agents", runtime, cell_image, gate_image, repository_locks=fixture.REPOSITORY_LOCKS, measurements_dir=md).start(Upstream(ANTHROPIC_UPSTREAM), REAL_BUDGET_USD)
    yield s
    s.close()
    s.write_evidence(request.module.SESSION_EXTRA(s) if hasattr(request.module, "SESSION_EXTRA") else None)


@pytest.fixture(scope="module")
def session(request, runtime, cell_image, gate_image):
    label = request.module.__name__.removeprefix("test_")
    from p15 import fixture
    from pathlib import Path
    md = Path(__file__).resolve().parents[3] / 'docs' / 'measurements' / 'p15-test-integrity'
    s = P14Session(label, runtime, cell_image, gate_image, repository_locks=fixture.REPOSITORY_LOCKS, measurements_dir=md).start(UNUSED_UPSTREAM)
    yield s
    s.close()
    if hasattr(request.module, "SESSION_EXTRA"):
        s.write_evidence(request.module.SESSION_EXTRA(s))
    else:
        s.write_evidence()
