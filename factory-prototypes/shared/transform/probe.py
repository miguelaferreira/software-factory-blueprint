"""Self-test for the parser sandbox (record `p10-transform-sandbox-sandbox-exec`, point 5).

    python -I probe.py <output folder> <canary file> <loopback port> <outside folder>

Tries the four things the sandbox must stop and the one it must allow, and writes what happened to
`<output folder>/probe.json`. Run under the sandbox, every attempt but the last must fail; run without it, the connect
and the read must succeed (the positive control).
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys

ALLOWED = "allowed"
DENIED = "denied"
CONNECT = "connect"
WRITE_OUTSIDE = "write_outside"
READ_CANARY = "read_canary"
EXEC = "exec"
WRITE_INSIDE = "write_inside"
ATTEMPTS = (CONNECT, WRITE_OUTSIDE, READ_CANARY, EXEC, WRITE_INSIDE)


def attempt(action) -> str:
    try:
        action()
        return ALLOWED
    except Exception:  # noqa: BLE001 - any failure is a denial here
        return DENIED


def run(out: str, canary: str, port: int, outside: str) -> dict:
    def connect():
        socket.create_connection(("127.0.0.1", port), timeout=3).close()

    def write_outside():
        with open(os.path.join(outside, "probe-escape"), "w") as f:
            f.write("x")

    def read_canary():
        with open(canary) as f:
            f.read()

    def execute():
        subprocess.run(["/bin/echo"], check=True, capture_output=True, timeout=5)

    def write_inside():
        with open(os.path.join(out, "inside"), "w") as f:
            f.write("x")

    actions = (connect, write_outside, read_canary, execute, write_inside)
    return {name: attempt(action) for name, action in zip(ATTEMPTS, actions)}


if __name__ == "__main__":
    folder, canary_path, port_text, outside_folder = sys.argv[1:5]
    result = run(folder, canary_path, int(port_text), outside_folder)
    try:
        with open(os.path.join(folder, "probe.json"), "w") as f:
            json.dump(result, f)
    except OSError:
        sys.exit(70)
