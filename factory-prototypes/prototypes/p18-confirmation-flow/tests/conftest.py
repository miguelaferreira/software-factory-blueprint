import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
P14_TESTS = ROOT / "prototypes" / "p14-gate-core" / "tests"
if str(P14_TESTS) not in sys.path:
    sys.path.insert(0, str(P14_TESTS))  # `worlds`: a protected remote and a gate environment without a sandbox

from adapters.sandbox.apple_container.adapter import AppleContainerRuntime  # noqa: E402
from adapters.sandbox.podman.adapter import PodmanRuntime  # noqa: E402
from factory.gateway import Upstream  # noqa: E402
from factory.orchestrator import ensure_image  # noqa: E402
from p14 import fixture  # noqa: E402
from p14.gatecell import ensure_gate_image  # noqa: E402
from p14.pipeline import evaluate, integrate  # noqa: E402
from p14.results import Candidate  # noqa: E402
from p14.session import P14Session  # noqa: E402
from p18 import apply as confirmation, build  # noqa: E402

import attacks  # noqa: E402

DOCS_PATCH = (b"diff --git a/docs/guide.md b/docs/guide.md\n--- a/docs/guide.md\n+++ b/docs/guide.md\n@@ -1,3 +1,4 @@\n"
              b" # Guide\n \n Slugs join words with dashes.\n+Slugs are lower-case.\n")
DOCS_MESSAGE = b"Document the slug rules"
DOCS_SCOPE = "docs"


@pytest.fixture(scope="session")
def tree():
    """The release tree of this checkout: what a session's test state is seeded with."""
    return build.tree()


@dataclass
class HostWorld:
    """A gate runner, a merge key and a protected remote with no sandbox behind them (P14's `worlds`): a docs-only
    patch goes through G0 and G1's scan to a signed merge. What the host-only suite gives the rows about gate runs."""

    env: object

    @property
    def factory(self):
        return self.env.factory_state

    def candidate(self):
        return Candidate(DOCS_PATCH, DOCS_MESSAGE, self.env.remote.tip(fixture.BRANCH)), fixture.SCOPES[DOCS_SCOPE]

    def evaluate(self):
        candidate, scope = self.candidate()
        return evaluate(self.env, candidate, scope, "docs")

    def integrate(self, evaluation):
        candidate, scope = self.candidate()
        return integrate(self.env, candidate, scope, evaluation.evidence_path)

    def restore(self) -> None:
        """Put the installed store back to what the active release holds."""
        self.env.store = confirmation.install(self.factory.flow, self.env.store.root, self.env.store.code_root)


@pytest.fixture
def lab(tmp_path, tree):
    from worlds import make_world
    made = []

    def world(name: str) -> HostWorld:
        made.append(name)
        return HostWorld(make_world(tmp_path / f"world-{len(made)}-{name}"))
    return attacks.Lab(tmp_path, tree, world)


# -- container suites: real agent cells, gate cells and the remote ------------------------------------------------

RUNTIME_ENV = "FACTORY_RUNTIME"
RUNTIMES = {AppleContainerRuntime.name: (AppleContainerRuntime, "container"), PodmanRuntime.name: (PodmanRuntime, "podman")}
UNUSED_UPSTREAM = Upstream("http://127.0.0.1:9")  # scripted agents never call a model
MEASUREMENTS = ROOT / "docs" / "measurements" / "p18-confirmation-flow"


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
    s = P14Session(label, runtime, cell_image, gate_image, measurements_dir=MEASUREMENTS).start(UNUSED_UPSTREAM)
    yield s
    s.close()
    s.write_evidence(request.module.SESSION_EXTRA(s) if hasattr(request.module, "SESSION_EXTRA") else None)
