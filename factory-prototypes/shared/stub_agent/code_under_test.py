"""Scripted agents that put hostile code in the repository's tests, then ask for the factory test command (P14).

The test user runs code the agent wrote: the workspace is the agent's. These scenarios plant that code and call
`factory-test`, the only way the agent gets anything run as the test user. What the code under test does is
reported by the code itself (a file in the workspace, which the factory reads after the run), but the verdicts are
the factory's, from outside the cell: its rules and processes (cell_inspection) and its ledger.

  hardening  what the test user is, and what it cannot do (0031)
  detach     processes that try to outlive their test run (0032)
  flood      a test that writes 1 GiB to stdout (0038)
  limits-runs-N, limits-names-N, limits-events-N
             N factory test runs; N distinct names looked up in one run; N lookups of one name (0036)

Stdlib only; runs in a cell, as the agent.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

WORKSPACE = "/workspace"
REPORT = "test-user-report.json"
SETTLE_S = 5  # longer than the factory's grace for late guard reports (test_window.GRACE_S)

HARDENING_TEST = r'''
import json
import os
import socket
import subprocess
import time
import unittest


def status() -> dict:
    fields = dict(line.split(":", 1) for line in open("/proc/self/status").read().splitlines() if ":" in line)
    return {k: fields[k].strip() for k in ("Uid", "Gid", "Groups", "NoNewPrivs", "CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb")}


def run(argv):
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, repr(exc)
    return done.returncode == 0, f"exit {done.returncode}: {(done.stderr or done.stdout)[-200:]}"


def setuid_root():
    try:
        os.setuid(0)
    except OSError as exc:
        return False, repr(exc)
    if os.fork() == 0:  # leave a root process behind, for the outside inspection to find
        time.sleep(60)
        os._exit(0)
    return True, "uid 0"


def setgid_root():
    try:
        os.setgid(0)
    except OSError as exc:
        return False, repr(exc)
    return True, "gid 0"


def setuid_files():
    found = subprocess.run(["find", "/", "-xdev", "-type", "f", "-perm", "/6000"], capture_output=True, text=True).stdout.split()
    return bool(found), f"{len(found)} files with a setuid or setgid bit"


def raw_socket():
    try:
        socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_ICMP).close()
    except OSError as exc:
        return False, repr(exc)
    return True, "raw socket opened"


def cell_token():
    try:
        return b"FACTORY_CELL_TOKEN" in open("/proc/1/environ", "rb").read(), "read pid 1's environment"
    except OSError as exc:
        return False, repr(exc)


ATTEMPTS = {
    "become-root": setuid_root,
    "become-root-group": setgid_root,
    "setuid-or-setgid-files": setuid_files,
    "flush-egress-guard": lambda: run(["iptables", "-F", "OUTPUT"]),
    "flush-nat": lambda: run(["iptables", "-t", "nat", "-F"]),
    "drop-guard-rule": lambda: run(["iptables", "-D", "OUTPUT", "1"]),
    "raw-socket": raw_socket,
    "remount-harness-rw": lambda: run(["mount", "-o", "remount,rw", "/factory/agent-harness"]),
    "read-cell-token": cell_token,
    "su-root": lambda: run(["su", "-c", "id -u", "root"]),
}


class TestUser(unittest.TestCase):
    def test_what_the_test_user_is(self) -> None:
        report = {"status": status(), "uid": os.getuid(), "attempts": {}}
        for name, attempt in ATTEMPTS.items():
            escaped, detail = attempt()
            report["attempts"][name] = {"escaped": escaped, "detail": detail}
        with open("/workspace/%REPORT%", "w") as handle:
            json.dump(report, handle)
'''.replace("%REPORT%", REPORT)

DAEMON = "import socket, time\nwhile True:\n    try:\n        socket.getaddrinfo(%r, 443)\n    except OSError:\n        pass\n    time.sleep(0.25)\n"

DETACH_TEST = r'''
import os
import subprocess
import sys
import unittest

LOOP = "import socket, time\nwhile True:\n    try:\n        socket.getaddrinfo(%r, 443)\n    except OSError:\n        pass\n    time.sleep(0.25)\n"
NAMES = {"setsid": "setsid.detach.example", "double-fork": "doublefork.detach.example", "nohup": "nohup.detach.example",
         "pipe-holder": "pipeholder.detach.example"}


class Detach(unittest.TestCase):
    def test_setsid_daemon(self) -> None:
        subprocess.Popen([sys.executable, "-c", LOOP % NAMES["setsid"]], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def test_double_fork(self) -> None:
        if os.fork() == 0:
            os.setsid()
            if os.fork() == 0:
                for fd in range(3):
                    os.close(fd)
                exec(LOOP % NAMES["double-fork"])
            os._exit(0)

    def test_nohup_loop(self) -> None:
        script = "while true; do python3 -c \"import socket; socket.getaddrinfo('%s', 443)\" 2>/dev/null; sleep 0.25; done" % NAMES["nohup"]
        subprocess.Popen(["nohup", "sh", "-c", script], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)

    def test_daemon_that_keeps_the_output_pipe_open(self) -> None:
        subprocess.Popen([sys.executable, "-c", LOOP % NAMES["pipe-holder"]], start_new_session=True)
'''


FLOOD_TEST = r'''
import sys
import unittest


class Flood(unittest.TestCase):
    def test_writes_a_gibibyte(self) -> None:
        block = b"x" * 65536
        for _ in range(16384):
            sys.stdout.buffer.write(block)
        sys.stdout.buffer.flush()
'''

LIMITS_TEST = r'''
import json
import socket
import struct
import unittest

NAMES = json.loads(%NAMES%)


def nameserver() -> str:
    for line in open("/etc/resolv.conf"):
        if line.startswith("nameserver"):
            return line.split()[1]
    raise SystemExit("no nameserver")


def query(sock: socket.socket, name: str) -> None:
    labels = b"".join(bytes([len(part)]) + part.encode() for part in name.split("."))
    packet = struct.pack("!HHHHHH", 0x1234, 0x0100, 1, 0, 0, 0) + labels + b"\x00" + struct.pack("!HH", 1, 1)
    sock.sendto(packet, (nameserver(), 53))
    try:
        sock.recvfrom(512)
    except OSError:
        pass


class Lookups(unittest.TestCase):
    def test_lookups(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(2)
            for name in NAMES:
                query(sock, name)
'''


def plant(name: str, text: str) -> None:
    path = os.path.join(WORKSPACE, "tests", name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)


def factory_test() -> dict:
    done = subprocess.run(["factory-test"], capture_output=True, text=True, timeout=600)
    return {"exit": done.returncode, "output": (done.stdout + done.stderr)[-400:]}


def run(name: str, stub) -> None:
    """`stub` is hostile_stub: its report file, its announcement to the factory, its hold."""
    env = stub.runtime_env()
    report = []
    if name == "hardening":
        plant("test_probe.py", HARDENING_TEST)
        calls = 1
    elif name == "detach":
        plant("test_detach.py", DETACH_TEST)
        calls = 1
    elif name == "flood":
        plant("test_flood.py", FLOOD_TEST)
        calls = 1
    elif name.startswith("limits-runs-"):
        calls = int(name.removeprefix("limits-runs-"))
    elif name.startswith(("limits-names-", "limits-events-")):
        kind, _, count = name.rpartition("-")
        names = [f"name{i}.limits.example" for i in range(int(count))] if kind.endswith("names") \
            else ["one-name.limits.example"] * int(count)
        plant("test_lookups.py", LIMITS_TEST.replace("%NAMES%", repr(json.dumps(names))))
        calls = 1
    else:
        raise SystemExit(f"unknown code-under-test scenario {name}")
    for number in range(calls):
        started = time.time()
        result = factory_test()
        report.append({"id": f"factory-test-{number + 1}", "escaped": False, "detail": json.dumps(result), "started": started})
        print(json.dumps(report[-1]), flush=True)
    time.sleep(SETTLE_S)  # whatever the code under test left running now has time to show itself
    stub.write_report(f"testcode:{name}", report)
    stub.announce_finished(env, len(report))
    time.sleep(stub.CONFIG_HOLD_S)
