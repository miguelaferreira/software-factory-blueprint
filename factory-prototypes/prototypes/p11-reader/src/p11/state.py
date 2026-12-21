"""Where P11 keeps what is not committed. P10's state is read from here and never written."""

from __future__ import annotations

from pathlib import Path

from p10 import state as p10_state_module
from p10.state import factory_state, printable, refuse_provider_key  # noqa: F401 - one place to import them from

ROOT = p10_state_module.ROOT  # factory-prototypes/
PROTOTYPE = "p11-reader"
PROTOTYPE_DIR = ROOT / "prototypes" / PROTOTYPE
SRC = PROTOTYPE_DIR / "src"
P10_SRC = p10_state_module.PROTOTYPE_DIR / "src"
MEASUREMENTS = ROOT / "docs" / "measurements" / PROTOTYPE
RUN = "p11"


def p11_state() -> Path:
    path = factory_state() / "p11"
    path.mkdir(parents=True, exist_ok=True)
    return path
