"""P11's tests. Host-only: no container, no model spend, no network beyond loopback.

The prototypes' `src` folders are put on the path here, not in `pyproject.toml`, so P11 adds no line to a setting
P20 edits.
"""

import os
import shutil
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parents[1] / "src"
P10_SRC = ROOT / "prototypes" / "p10-token-economics" / "src"
for folder in (P10_SRC, SRC, Path(__file__).resolve().parent):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from p10 import state  # noqa: E402

TEST_STATE_PREFIX = "p11-test-"
NO_GATEWAY = "http://127.0.0.1:9"  # the discard port: nothing answers there


@pytest.fixture(autouse=True)
def no_provider_key(monkeypatch):
    """No test may hold a provider key or reach a real gateway, even when the operator has one running."""
    from p10 import client
    for name in state.KEY_ENVS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(client, "DEFAULT_GATEWAY", NO_GATEWAY)


@pytest.fixture
def state_dir(monkeypatch):
    """A throwaway state folder under the checkout: the sandboxes hide files under /Users, so canaries and pages
    have to live there for the tests to prove anything."""
    path = ROOT / ".factory" / f"{TEST_STATE_PREFIX}{uuid.uuid4().hex[:10]}"
    path.mkdir(parents=True)
    monkeypatch.setenv(state.STATE_ENV, str(path))
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture(scope="session")
def parser_sandbox():
    from adapters.parser_sandbox.macos_sandbox_exec.adapter import MacosSandboxExec
    box = MacosSandboxExec()
    if not box.available():
        pytest.skip("sandbox-exec is not available: nothing is parsed without it")
    return box


@pytest.fixture(scope="session")
def fetch_sandbox():
    from adapters.fetch_sandbox.macos_sandbox_exec.adapter import MacosFetchSandbox
    box = MacosFetchSandbox()
    if not box.available():
        pytest.skip("sandbox-exec is not available: nothing is fetched without it")
    return box


def has_third_party() -> bool:
    """Whether the Z3 transform packages are installed. Looked up, not imported: the tests are Z1."""
    from importlib.util import find_spec
    return find_spec("markdownify") is not None


needs_third_party = pytest.mark.skipif(
    not has_third_party(), reason="the p10-transform dependency group is not installed (uv sync --group p10-transform)")
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
