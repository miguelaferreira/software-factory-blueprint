"""Where P10 keeps what is not committed, and the checks every entry point makes first.

The state folder is `$FACTORY_STATE_DIR`, or `.factory/` in the main checkout (found through git's common
directory), so a worktree and the main checkout share one corpus and one operator key (record
`p10-source-catalogue-and-frozen-corpus`, point 6).
"""

from __future__ import annotations

import os
import subprocess
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]  # factory-prototypes/
PROTOTYPE_DIR = ROOT / "prototypes" / "p10-token-economics"
PROTOTYPE = "p10-token-economics"
STATE_ENV = "FACTORY_STATE_DIR"
KEY_ENVS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_ADMIN_KEY")
MESSAGE_KEY = ("P10 scripts must not hold the provider key ({name} is set in this shell). Only the gateway session "
               "holds it: unset it here and start the gateway with scripts/start_gateway.sh in another shell.")
MEASUREMENTS = ROOT / "docs" / "measurements" / PROTOTYPE


def factory_state() -> Path:
    override = os.environ.get(STATE_ENV)
    if override:
        return Path(override).resolve()
    try:
        common = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                capture_output=True, text=True, check=True, timeout=10).stdout.strip()
        main_checkout = Path(common).parent / ROOT.name
        if main_checkout.is_dir():
            return main_checkout / ".factory"
    except (subprocess.SubprocessError, OSError):
        pass
    return ROOT / ".factory"


def p10_state() -> Path:
    path = factory_state() / "p10"
    path.mkdir(parents=True, exist_ok=True)
    return path


def refuse_provider_key() -> None:
    """Exit at once if this process could call the provider itself (record `p10-metered-calls-from-a-host-process`)."""
    for name in KEY_ENVS:
        if os.environ.get(name):
            sys.exit(MESSAGE_KEY.format(name=name))


def printable(text: str, limit: int | None = None) -> str:
    """Text safe to show on a terminal: control and format characters removed (they can rewrite the screen)."""
    kept = "".join(c for c in text if c in "\n\t" or unicodedata.category(c)[0] != "C")
    return kept if limit is None else kept[:limit]
