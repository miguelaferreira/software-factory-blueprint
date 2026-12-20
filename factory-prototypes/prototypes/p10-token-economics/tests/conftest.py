"""P10's tests. Host-only: no container, no model spend, no network beyond loopback.

The prototype's `src` is put on the path here, not in `pyproject.toml`, so P10 adds no line to a setting P18 edits.
"""

import os
import shutil
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from p10 import state  # noqa: E402

KEY_ENVS = state.KEY_ENVS
TEST_STATE_PREFIX = "p10-test-"


NO_GATEWAY = "http://127.0.0.1:9"  # the discard port: nothing answers there


@pytest.fixture(autouse=True)
def no_provider_key(monkeypatch):
    """No test may hold a provider key or reach a real gateway, even when the operator has one running."""
    from p10 import client
    for name in KEY_ENVS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(client, "DEFAULT_GATEWAY", NO_GATEWAY)


@pytest.fixture
def state_dir(monkeypatch):
    """A throwaway state folder under the checkout: the parser sandbox hides files under /Users, so the canary and
    the pages have to live there for the tests to prove anything."""
    path = ROOT / ".factory" / f"{TEST_STATE_PREFIX}{uuid.uuid4().hex[:10]}"
    path.mkdir(parents=True)
    monkeypatch.setenv(state.STATE_ENV, str(path))
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture(scope="session")
def sandbox():
    from adapters.parser_sandbox.macos_sandbox_exec.adapter import MacosSandboxExec
    box = MacosSandboxExec()
    if not box.available():
        pytest.skip("sandbox-exec is not available: the transforms do not run without it")
    return box


def has_third_party() -> bool:
    """Whether the Z3 transform packages are installed. Looked up, not imported: the tests are Z1."""
    from importlib.util import find_spec
    return all(find_spec(name) is not None for name in ("markdownify", "trafilatura"))


needs_third_party = pytest.mark.skipif(
    not has_third_party(), reason="the p10-transform dependency group is not installed (uv sync --group p10-transform)")
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
