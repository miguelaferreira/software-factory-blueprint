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
