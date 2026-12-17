"""The module names the gate image installs, from the image itself (0039).

`python -m p14.gatelock` builds the gate image if it is missing, asks it for the top-level module names of
everything installed in its tool environment, and writes them to `shared/gate/lock/installed-modules.json`. G0 reads that
file; it is part of the gate-set version, and a container test checks that the image still says what the file says.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from adapters.sandbox.interface import SandboxRuntime
from p14 import gatecell

LOCK_FILE = gatecell.GATE_CONTEXT / "gate" / "lock" / "installed-modules.json"
STEP = {"name": "installed-modules", "argv": ["python3", "/factory/bin/installed_modules.py"], "timeout_s": 60, "env": {}}


def derive(runtime: SandboxRuntime, image: str) -> list[str]:
    with tempfile.TemporaryDirectory(prefix="gate-lock-") as work:
        run = gatecell.run_job(runtime, image, [STEP], Path(work), store=None, timeout_s=120, gate="lock")
    if run.error or len(run.steps) != 1 or run.steps[0]["exit_code"] != 0:
        raise RuntimeError(f"the gate image did not list its modules: {run.error or run.steps}")
    return json.loads(run.steps[0]["output"])


def main() -> int:
    from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
    runtime = AppleContainerRuntime()
    runtime.ensure_ready()
    image, _built = gatecell.ensure_gate_image(runtime)
    names = derive(runtime, image)
    LOCK_FILE.write_text(json.dumps(names, indent=1) + "\n")
    print(f"{len(names)} names from {image} written to {LOCK_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
