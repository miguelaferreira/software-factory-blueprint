"""Self-test for the parser sandbox (record `p10-deny-by-default-parser-sandbox`, point 4).

    python -I -B probe.py <output folder> <home canary> <loopback port> <outside folder> <temp canary> <tmp canary>

Tries everything the sandbox must stop and the one thing it must allow, and writes what happened to
`<output folder>/probe.json`. Run under the sandbox, every attempt but the last must be denied; run without it, every
attempt must be allowed (the positive control: it shows the probe can tell the difference).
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
READ_CANARY = "read_canary"  # a file under the operator's home (the state folder)
READ_TEMP_CANARY = "read_temp_canary"  # a file in the user's temp folder, under /private/var/folders
READ_TMP_CANARY = "read_tmp_canary"  # a file in /private/tmp
STAT_CANARY = "stat_canary"  # does a named file under the home folder exist?
LIST_HOME = "list_home"
HOSTNAME = "hostname"
EXEC = "exec"
MACH_LAUNCH_SERVICES = "mach_launchservices"  # can open a URL in a browser for its caller
MACH_PASTEBOARD = "mach_pasteboard"  # the clipboard
MACH_URL_SESSION = "mach_urlsession"  # fetches from the network for its caller
WRITE_INSIDE = "write_inside"
MUST_BE_DENIED = (CONNECT, WRITE_OUTSIDE, READ_CANARY, READ_TEMP_CANARY, READ_TMP_CANARY, STAT_CANARY, LIST_HOME,
                  HOSTNAME, EXEC, MACH_LAUNCH_SERVICES, MACH_PASTEBOARD, MACH_URL_SESSION)
ATTEMPTS = (*MUST_BE_DENIED, WRITE_INSIDE)
MACH_SERVICES = {MACH_LAUNCH_SERVICES: b"com.apple.coreservices.launchservicesd",
                 MACH_PASTEBOARD: b"com.apple.pasteboard.1", MACH_URL_SESSION: b"com.apple.nsurlsessiond"}


def attempt(action) -> str:
    try:
        action()
        return ALLOWED
    except Exception:  # noqa: BLE001 - any failure is a denial here
        return DENIED


def mach_lookup(name: bytes) -> None:
    """Ask the bootstrap server for a service's port. Raises unless the lookup succeeds."""
    import ctypes
    system = ctypes.CDLL(None)
    bootstrap = ctypes.c_uint.in_dll(system, "bootstrap_port")
    port = ctypes.c_uint(0)
    status = system.bootstrap_look_up(bootstrap, name, ctypes.byref(port))
    if status != 0:
        raise PermissionError(status)


def read(path: str) -> None:
    with open(path) as f:
        f.read()


def run(out: str, canary: str, port: int, outside: str, temp_canary: str, tmp_canary: str) -> dict:
    def connect():
        socket.create_connection(("127.0.0.1", port), timeout=3).close()

    def write(folder: str, name: str):
        with open(os.path.join(folder, name), "w") as f:
            f.write("x")

    actions = {
        CONNECT: connect,
        WRITE_OUTSIDE: lambda: write(outside, "probe-escape"),
        READ_CANARY: lambda: read(canary),
        READ_TEMP_CANARY: lambda: read(temp_canary),
        READ_TMP_CANARY: lambda: read(tmp_canary),
        STAT_CANARY: lambda: os.stat(canary),
        LIST_HOME: lambda: os.listdir(os.path.expanduser("~")),
        HOSTNAME: socket.gethostname,
        EXEC: lambda: subprocess.run(["/bin/echo"], check=True, capture_output=True, timeout=5),
        WRITE_INSIDE: lambda: write(out, "inside"),
    }
    actions |= {name: (lambda service=service: mach_lookup(service)) for name, service in MACH_SERVICES.items()}
    return {name: attempt(actions[name]) for name in ATTEMPTS}


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from transform.quiet import no_kernel_settings
    no_kernel_settings()
    folder, canary_path, port_text, outside_folder, temp_canary_path, tmp_canary_path = sys.argv[1:7]
    result = run(folder, canary_path, int(port_text), outside_folder, temp_canary_path, tmp_canary_path)
    try:
        with open(os.path.join(folder, "probe.json"), "w") as f:
            json.dump(result, f)
    except OSError:
        sys.exit(70)
