import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
for extra in (ROOT / "prototypes" / "p18-confirmation-flow" / "tests", ROOT / "prototypes" / "p14-gate-core" / "tests"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from p18 import build  # noqa: E402

import lab  # noqa: E402


@pytest.fixture(scope="session")
def tree():
    """The release tree of this checkout: what a test's confirmation state is seeded with."""
    return build.tree()


@pytest.fixture
def host(tmp_path, tree):
    return lab.Host.make(tmp_path / "host", tree)
