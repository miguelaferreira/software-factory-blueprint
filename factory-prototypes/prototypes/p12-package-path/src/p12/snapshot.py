"""The dated inputs every measurement names (0137 point 1). They are under `.factory/`, outside git."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from p12.service import STATE

DATE = "2026-12-21"
SNAPSHOT = STATE / "snapshot" / DATE
EXPORTS = {"npm": SNAPSHOT / "osv-npm" / "all.zip", "pypi": SNAPSHOT / "osv-pypi" / "all.zip"}


def inputs(*paths: Path) -> dict[str, str]:
    """path below the state folder -> sha256, for a measurement's record."""
    found = {}
    for path in paths:
        with path.open("rb") as handle:
            found[str(path.relative_to(STATE))] = hashlib.file_digest(handle, "sha256").hexdigest()
    return found


def name_lists() -> dict[str, dict]:
    return {p.parent.name: json.loads(p.read_text()) for p in sorted((STATE / "names").glob("*/names.json"))}
