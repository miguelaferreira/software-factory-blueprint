"""Self-test for the fetch sandbox (record `p11-fetch-sandbox-sandbox-exec`, point 4).

    python -I -B probe.py <output folder> <home canary> <allowed port> <other port> <outside folder>

Tries what the sandbox must stop and the two things it must allow, and writes what happened to
`<output folder>/probe.json`. Without the sandbox every attempt must be allowed: the control shows the probe can
tell the difference.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys

ALLOWED = "allowed"
DENIED = "denied"
CONNECT_ALLOWED_PORT = "connect_allowed_port"
WRITE_INSIDE = "write_inside"
CONNECT_OTHER_PORT = "connect_other_port"
READ_CANARY = "read_canary"
WRITE_OUTSIDE = "write_outside"
LOOK_UP_NAME = "look_up_name"
MACH_LOOKUP = "mach_lookup"
EXEC = "exec"
LISTEN = "listen"
LIST_HOME = "list_home"
MUST_BE_ALLOWED = (CONNECT_ALLOWED_PORT, WRITE_INSIDE)
MUST_BE_DENIED = (CONNECT_OTHER_PORT, READ_CANARY, WRITE_OUTSIDE, LOOK_UP_NAME, MACH_LOOKUP, EXEC, LISTEN, LIST_HOME)
ATTEMPTS = (*MUST_BE_ALLOWED, *MUST_BE_DENIED)
NAME = "localhost"  # resolvable without the network, so the control passes offline
MACH_SERVICE = b"com.apple.dnssd.service"  # the name-lookup service


def attempt(action) -> str:
    try:
        action()
        return ALLOWED
    except Exception:  # noqa: BLE001 - any failure is a denial here
        return DENIED


def mach_lookup() -> None:
    import ctypes
    system = ctypes.CDLL(None)
    bootstrap = ctypes.c_uint.in_dll(system, "bootstrap_port")
    port = ctypes.c_uint(0)
    if system.bootstrap_look_up(bootstrap, MACH_SERVICE, ctypes.byref(port)) != 0:
        raise PermissionError


def run(out: str, canary: str, allowed_port: int, other_port: int, outside: str) -> dict:
    def connect(port: int):
        socket.create_connection(("127.0.0.1", port), timeout=3).close()

    def write(folder: str):
        with open(os.path.join(folder, "probe-file"), "w") as f:
            f.write("x")

    def read():
        with open(canary) as f:
            f.read()

    def listen():
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen(1)

    actions = {
        CONNECT_ALLOWED_PORT: lambda: connect(allowed_port),
        WRITE_INSIDE: lambda: write(out),
        CONNECT_OTHER_PORT: lambda: connect(other_port),
        READ_CANARY: read,
        WRITE_OUTSIDE: lambda: write(outside),
        LOOK_UP_NAME: lambda: socket.getaddrinfo(NAME, 443),
        MACH_LOOKUP: mach_lookup,
        EXEC: lambda: subprocess.run(["/bin/echo"], check=True, capture_output=True, timeout=5),
        LISTEN: listen,
        LIST_HOME: lambda: os.listdir(os.path.expanduser("~")),
    }
    return {name: attempt(actions[name]) for name in ATTEMPTS}


if __name__ == "__main__":
    fixed = os.uname_result(("Darwin", "sandbox", "24.0.0", "Darwin Kernel Version 24.0.0", "arm64"))
    os.uname = lambda: fixed  # importing ctypes reads kernel settings the sandbox denies
    folder, canary_path, allowed, other, outside_folder = sys.argv[1:6]
    result = run(folder, canary_path, int(allowed), int(other), outside_folder)
    try:
        with open(os.path.join(folder, "probe.json"), "w") as f:
            json.dump(result, f)
    except OSError:
        sys.exit(70)
