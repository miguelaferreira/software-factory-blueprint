#!/usr/bin/env python3
"""Runs the steps of one gate job in a gate cell and prints one result line (stdlib only).

The job comes from Z1 in FACTORY_GATE_JOB: {"steps": [{"name", "argv", "timeout_s", "env"}]}. Each step
runs as an unprivileged user with no capabilities, in /work, in a clean environment. A step that
exceeds its timeout is killed with its process group and reported as timed out. The cell has no
network. The result line carries what each step printed, cut to a fixed size.

The line is not unforgeable: code under test shares the cell, so a G2 result stays marked
`integrity: unverified` until P15 collects results out of process.
"""

import json
import os
import signal
import subprocess
import sys
import time

MARKER = "FACTORY-GATE-RESULT "
UID = "1000"
MAX_OUTPUT = 20000
PATH = "/opt/gate-tools/bin:/usr/local/bin:/usr/bin:/bin"
DROP = ["setpriv", f"--reuid={UID}", f"--regid={UID}", "--clear-groups", "--inh-caps=-all", "--bounding-set=-all",
        "--no-new-privs", "--"]


def run_step(step: dict) -> dict:
    env = {"PATH": PATH, "HOME": "/tmp", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", **step.get("env", {})}
    argv = DROP + ["env", "-i", *[f"{k}={v}" for k, v in sorted(env.items())], *step["argv"]]
    started = time.monotonic()
    proc = subprocess.Popen(argv, cwd="/work", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        out, _ = proc.communicate(timeout=step["timeout_s"])
        timed_out = False
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        out, _ = proc.communicate()
        timed_out = True
    text = out.decode(errors="replace")
    return {"name": step["name"], "exit_code": proc.returncode, "timed_out": timed_out,
            "duration_s": round(time.monotonic() - started, 3), "output": text[-MAX_OUTPUT:],
            "output_truncated": len(text) > MAX_OUTPUT}


def main() -> int:
    job = json.loads(os.environ["FACTORY_GATE_JOB"])
    results = [run_step(step) for step in job["steps"]]
    print(MARKER + json.dumps({"steps": results}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
