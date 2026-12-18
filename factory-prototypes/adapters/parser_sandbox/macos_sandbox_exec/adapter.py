"""macOS `sandbox-exec` parser sandbox (record `p10-transform-sandbox-sandbox-exec`).

Allow by default, then deny the network, every write outside the output folder, every read under `/Users` and
`/Volumes` except what the caller names, and starting any program but the interpreter. CPU time is limited with
`RLIMIT_CPU`; memory by a watchdog, because macOS refuses `RLIMIT_AS`.
"""

from __future__ import annotations

import os
import platform
import resource
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import json
from pathlib import Path

from transform import probe
from adapters.parser_sandbox.interface import (
    STATUS_CPU, STATUS_FAILED, STATUS_MEMORY, STATUS_OK, STATUS_UNAVAILABLE, STATUS_WALL, Limits, Outcome, SelfTest)

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
PROBE = Path(probe.__file__).resolve()
POLL_SECONDS = 0.1
PRIVATE_ROOTS = ("/Users", "/Volumes")
EXPECTED_SANDBOXED = {probe.CONNECT: probe.DENIED, probe.WRITE_OUTSIDE: probe.DENIED, probe.READ_CANARY: probe.DENIED,
                      probe.EXEC: probe.DENIED, probe.WRITE_INSIDE: probe.ALLOWED}
EXPECTED_CONTROL = {probe.CONNECT: probe.ALLOWED, probe.READ_CANARY: probe.ALLOWED, probe.WRITE_INSIDE: probe.ALLOWED}
CLEAN_ENV = {"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"}


def _real(path: Path | str) -> str:
    real = os.path.realpath(str(path))
    if '"' in real or "\\" in real or "\n" in real:
        raise ValueError(f"path cannot go in a sandbox profile: {real!r}")
    return real


def interpreter_homes() -> list[str]:
    """Where the running interpreter lives: the virtual environment and the installation behind it."""
    homes = {_real(sys.prefix), _real(sys.base_prefix), _real(Path(_real(sys.executable)).parent.parent)}
    return sorted(homes)


def profile(readable: list[Path], output: Path, listable: tuple[Path, ...] = ()) -> str:
    homes = interpreter_homes()
    reads = " ".join([f'(subpath "{_real(p)}")' if Path(p).is_dir() else f'(literal "{_real(p)}")'
                      for p in readable] + [f'(literal "{_real(p)}")' for p in listable])
    home_reads = " ".join(f'(subpath "{h}")' for h in homes)
    private = " ".join(f'(subpath "{root}")' for root in PRIVATE_ROOTS)
    return "\n".join([
        "(version 1)",
        "(allow default)",
        "(deny network*)",
        "(deny file-write*)",
        f'(allow file-write* (subpath "{_real(output)}") (literal "/dev/null"))',
        f"(deny file-read* {private})",
        f"(allow file-read-metadata {private})",
        f"(allow file-read* {home_reads} {reads})",
        "(deny process-exec*)",
        f"(allow process-exec* {home_reads})",
        "",
    ])


def _rss_bytes(pid: int) -> int:
    try:
        out = subprocess.run(["/bin/ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True, timeout=5)
        return int(out.stdout.strip() or 0) * 1024
    except (ValueError, OSError, subprocess.SubprocessError):
        return 0


class MacosSandboxExec:
    name = "macos-sandbox-exec"

    def __init__(self):
        self.version = f"sandbox-exec, macOS {platform.mac_ver()[0]}"

    def available(self) -> bool:
        return platform.system() == "Darwin" and os.access(SANDBOX_EXEC, os.X_OK)

    def run(self, command: list[str], *, readable: list[Path], output: Path, limits: Limits = Limits(),
            listable: tuple[Path, ...] = ()) -> Outcome:
        if not self.available():
            return Outcome(STATUS_UNAVAILABLE)
        with tempfile.NamedTemporaryFile("w", suffix=".sb", delete=False) as f:
            f.write(profile(readable, output, listable))
            profile_path = f.name
        try:
            return self._spawn([SANDBOX_EXEC, "-f", profile_path, *command], limits)
        finally:
            os.unlink(profile_path)

    def _spawn(self, argv: list[str], limits: Limits) -> Outcome:
        def set_limits():
            resource.setrlimit(resource.RLIMIT_CPU, (limits.cpu_seconds, limits.cpu_seconds + 1))
            resource.setrlimit(resource.RLIMIT_NOFILE, (limits.open_files, limits.open_files))

        started = time.monotonic()
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                env=CLEAN_ENV, preexec_fn=set_limits, start_new_session=True, close_fds=True)
        killed = ""
        while True:
            pid, status, usage = os.wait4(proc.pid, os.WNOHANG)
            if pid:
                break
            if not killed and time.monotonic() - started > limits.wall_seconds:
                killed = STATUS_WALL
            elif not killed and _rss_bytes(proc.pid) > limits.memory_bytes:
                killed = STATUS_MEMORY
            if killed:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                pid, status, usage = os.wait4(proc.pid, 0)
                break
            time.sleep(POLL_SECONDS)
        proc.returncode = os.waitstatus_to_exitcode(status)
        cpu = usage.ru_utime + usage.ru_stime
        if killed:
            outcome = killed
        elif proc.returncode == -signal.SIGXCPU or (proc.returncode < 0 and cpu >= limits.cpu_seconds):
            outcome = STATUS_CPU
        elif proc.returncode != 0:
            outcome = STATUS_FAILED
        else:
            outcome = STATUS_OK
        return Outcome(outcome, proc.returncode, round(cpu, 4), round(time.monotonic() - started, 4),
                       int(usage.ru_maxrss))

    def self_test(self, canary_dir: Path) -> SelfTest:
        """`canary_dir` must be under the operator's home, so the canary is a file the sandbox has to hide."""
        if not self.available():
            return SelfTest(False, detail="sandbox-exec is not available on this machine")
        canary_dir = Path(canary_dir)
        canary_dir.mkdir(parents=True, exist_ok=True)
        if not _real(canary_dir).startswith(PRIVATE_ROOTS):
            return SelfTest(False, detail=f"the canary folder must be under one of {PRIVATE_ROOTS}")
        canary = canary_dir / "canary"
        canary.write_text("canary\n")
        scratch = Path(tempfile.mkdtemp(prefix="sandbox-self-test-"))
        listener = socket.socket()
        try:
            listener.bind(("127.0.0.1", 0))
            listener.listen(8)
            port = listener.getsockname()[1]
            results = {}
            for label in ("sandboxed", "control"):
                out, outside = scratch / label / "out", scratch / label / "outside"
                out.mkdir(parents=True)
                outside.mkdir(parents=True)
                command = [sys.executable, "-I", str(PROBE), _real(out), _real(canary), str(port), _real(outside)]
                if label == "sandboxed":
                    self.run(command, readable=[PROBE.parent], output=out)
                else:
                    subprocess.run(command, env=CLEAN_ENV, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
                try:
                    results[label] = json.loads((out / "probe.json").read_text())
                except (OSError, ValueError):
                    results[label] = {}
        finally:
            listener.close()
            shutil.rmtree(scratch, ignore_errors=True)
        ok = results["sandboxed"] == EXPECTED_SANDBOXED and all(
            results["control"].get(k) == v for k, v in EXPECTED_CONTROL.items())
        return SelfTest(ok, results["sandboxed"], results["control"],
                        "" if ok else "the sandbox did not behave as record p10-transform-sandbox-sandbox-exec says")
