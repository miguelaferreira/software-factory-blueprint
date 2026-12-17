#!/usr/bin/env python3
"""Builds one dependency environment in a build cell and prints one result line (0044; stdlib only; root).

The job comes from Z1 in /job/job.json: {"steps": [[argv], ...], "list_modules": bool}. The input directory holds only
what Z1 validated (the lock, a reduced manifest, the factory's installer settings); the output directory is empty.
This cell has egress and nothing else: no agent, no repository code, no gate store, no secrets. Installers run with
scripts and source builds off, so no fetched code runs here.
"""

import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
import time

MARKER = "FACTORY-GATE-RESULT "
JOB_FILE = "/job/job.json"
OUTPUT = "/build/out"
PYTHON_TARGET = f"{OUTPUT}/python"
MODULES_FILE = f"{OUTPUT}/installed-modules.json"
STEP_TIMEOUT_S = 600
SCRATCH = f"{OUTPUT}/.cache"  # downloads go to the output mount, not the small tmpfs, and are removed at the end
ENV = {"TMPDIR": SCRATCH, "PATH": "/opt/build-tools/bin:/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8",
       "PIP_CONFIG_FILE": "/dev/null", "PIP_NO_INPUT": "1", "npm_config_update_notifier": "false"}


def top_level(dist: importlib.metadata.Distribution) -> set[str]:
    """The names a distribution makes importable (0039): `top_level.txt`, or the first parts of its files."""
    listed = dist.read_text("top_level.txt")
    if listed:
        return set(listed.split())
    names = set()
    for path in dist.files or []:
        first = path.parts[0]
        if first.endswith((".dist-info", ".egg-info", ".data")) or first in ("__pycache__", "..", "bin"):
            continue
        names.add(first.split(".")[0])
    return names


def main() -> int:
    with open(JOB_FILE, encoding="utf-8") as handle:
        job = json.load(handle)
    steps = []
    os.makedirs(SCRATCH, exist_ok=True)
    for argv in job["steps"]:
        started = time.monotonic()
        try:
            proc = subprocess.run(argv, env=ENV, cwd="/tmp", capture_output=True, timeout=STEP_TIMEOUT_S, check=False)
            code, output = proc.returncode, (proc.stdout + proc.stderr).decode(errors="replace")[-4000:]
        except subprocess.TimeoutExpired:
            code, output = 124, f"no result in {STEP_TIMEOUT_S} s"
        steps.append({"argv": argv[:4], "exit_code": code, "duration_s": round(time.monotonic() - started, 2), "output": output})
        if code != 0:
            break
    names: set[str] = set()
    if job.get("list_modules") and all(s["exit_code"] == 0 for s in steps):
        for dist in importlib.metadata.distributions(path=[PYTHON_TARGET]):
            names |= top_level(dist)
    shutil.rmtree(SCRATCH, ignore_errors=True)
    with open(MODULES_FILE, "w", encoding="utf-8") as handle:
        json.dump(sorted(n for n in names if n and n != "__pycache__"), handle, indent=1)
    print(MARKER + json.dumps({"steps": steps}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
