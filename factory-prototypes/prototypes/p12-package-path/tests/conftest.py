"""P12's tests. Unit tests are host-only: a local test registry on loopback, no outside request, no model spend."""

import datetime as dt
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PROTOTYPES = ROOT / "prototypes"
for folder in (PROTOTYPES / "p10-token-economics" / "src", PROTOTYPES / "p11-reader" / "src",
               PROTOTYPES / "p12-package-path" / "src", Path(__file__).resolve().parent):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

NOW = dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc)


@pytest.fixture(autouse=True)
def no_provider_key(monkeypatch):
    for name in [n for n in os.environ if n.endswith("_API_KEY") or n.endswith("_AUTH_TOKEN")]:
        monkeypatch.delenv(name, raising=False)


# -- container suites ------------------------------------------------------------------------------------------------------

RUNTIME_ENV = "FACTORY_RUNTIME"


@pytest.fixture(scope="session")
def runtime():
    import shutil

    from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
    from adapters.sandbox.podman.adapter import PodmanRuntime
    kinds = {AppleContainerRuntime.name: (AppleContainerRuntime, "container"), PodmanRuntime.name: (PodmanRuntime, "podman")}
    name = os.environ.get(RUNTIME_ENV, AppleContainerRuntime.name)
    if name not in kinds:
        pytest.fail(f"{RUNTIME_ENV}={name}: expected one of {sorted(kinds)}")
    cls, cli = kinds[name]
    if not shutil.which(cli):
        pytest.skip(f"{cli} CLI not installed")
    found = cls()
    found.ensure_ready()
    return found


@pytest.fixture(scope="module")
def lab(runtime):
    from factory.gateway import Upstream
    from factory.orchestrator import ensure_image
    from p12 import fixtures
    from p12.lab import Lab
    from p14.gatecell import ensure_gate_image
    found = Lab("corpus", runtime, ensure_image(runtime, {})[0], ensure_gate_image(runtime)[0], popular=fixtures.WIDELY_USED).start(Upstream("http://127.0.0.1:9"))
    yield found
    found.close()
