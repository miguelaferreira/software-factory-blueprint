"""macOS `sandbox-exec` parser sandbox (record `p10-deny-by-default-parser-sandbox`).

Deny by default. The profile allows nine things, each found by removing it and watching the worker fail: running and
reading the interpreter, reading the virtual environment, the worker's code, the one input and `/`, listing the import
roots, the metadata of the folders on the way to those, and writing the output folder. No network, no Mach service, no
IPC, no IOKit, no kernel settings, no other program. CPU time is limited with `RLIMIT_CPU`; memory by a watchdog,
because macOS refuses `RLIMIT_AS`.
"""

from __future__ import annotations

import hashlib
import json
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
from pathlib import Path

from transform import probe
from adapters.parser_sandbox.interface import (
    STATUS_CPU, STATUS_FAILED, STATUS_MEMORY, STATUS_OK, STATUS_UNAVAILABLE, STATUS_WALL, Limits, Outcome, SelfTest)

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
PROBE = Path(probe.__file__).resolve()
POLL_SECONDS = 0.1
PRIVATE_TMP = "/private/tmp"
EXPECTED_SANDBOXED = {name: probe.DENIED for name in probe.MUST_BE_DENIED} | {probe.WRITE_INSIDE: probe.ALLOWED}
EXPECTED_CONTROL = dict.fromkeys(probe.ATTEMPTS, probe.ALLOWED)
CLEAN_ENV = {"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"}
INTERPRETER_FLAGS = ("-I", "-B")  # isolated, and no bytecode written next to code it may only read
ROLE_INTERPRETER = "<interpreter install>"
ROLE_VENV = "<virtual environment>"
ROLE_READABLE = "<worker code and input>"
ROLE_LISTABLE = "<import roots>"
ROLE_ANCESTORS = "<ancestor folders and links>"
ROLE_OUTPUT = "<output folder>"
PROFILE = """(version 1)
(deny default)
(allow process-exec* {interpreter_exec})
(allow file-read* file-map-executable {interpreter} {venv})
(allow file-read* {readable} (literal "/"))
(allow file-read-data {listable})
(allow file-read-metadata {ancestors})
(allow file-write* {output})
"""


def _quoted(path: str) -> str:
    if '"' in path or "\\" in path or "\n" in path:
        raise ValueError(f"path cannot go in a sandbox profile: {path!r}")
    return f'"{path}"'


def _real(path: Path | str) -> str:
    return os.path.realpath(str(path))


def path_steps(path: Path | str) -> set[str]:
    """Every path the kernel looks at while resolving `path`: each folder on the way, each symbolic link, and what
    each link points to. These get `file-read-metadata` and nothing else."""
    seen: set[str] = set()
    todo = [os.path.abspath(str(path))]
    while todo:
        parts = Path(todo.pop()).parts
        current = Path(parts[0])
        for index, part in enumerate(parts[1:], start=1):
            current = current / part
            text = str(current)
            if text in seen:
                continue
            seen.add(text)
            if os.path.islink(text):
                target = os.path.normpath(os.path.join(os.path.dirname(text), os.readlink(text)))
                todo.append(os.path.join(target, *parts[index + 1:]))
                break
    return seen


def interpreter_homes() -> list[str]:
    """Where the running interpreter is installed (the folder its binary and standard library live under)."""
    base = _real(sys.base_prefix)
    binary = _real(sys.executable)
    homes = {base}
    if not binary.startswith(base + os.sep):
        homes.add(str(Path(binary).parent.parent))
    return sorted(homes)


def profile(readable: list[Path], output: Path, listable: tuple[Path, ...] = ()) -> str:
    homes = interpreter_homes()
    venv = _real(sys.prefix)
    reads = [f"(subpath {_quoted(_real(p))})" if Path(p).is_dir() else f"(literal {_quoted(_real(p))})"
             for p in readable]
    steps: set[str] = set()
    for path in [sys.executable, sys.prefix, *homes, *readable, *listable, output]:
        steps |= path_steps(path) | path_steps(_real(path))
    return PROFILE.format(
        interpreter_exec=" ".join(f"(subpath {_quoted(h)})" for h in homes),
        interpreter=" ".join(f"(subpath {_quoted(h)})" for h in homes),
        venv=f"(subpath {_quoted(venv)})",
        readable=" ".join(reads),
        listable=" ".join(f"(literal {_quoted(_real(p))})" for p in listable) or '(literal "/")',
        ancestors=" ".join(f"(literal {_quoted(s)})" for s in sorted(steps)),
        output=f"(subpath {_quoted(_real(output))})",
    )


def profile_hash() -> str:
    """The hash of the profile with this machine's paths replaced by their roles: it changes when the rules do."""
    template = PROFILE.format(interpreter_exec=ROLE_INTERPRETER, interpreter=ROLE_INTERPRETER, venv=ROLE_VENV,
                              readable=ROLE_READABLE, listable=ROLE_LISTABLE, ancestors=ROLE_ANCESTORS,
                              output=ROLE_OUTPUT)
    return hashlib.sha256((template + " ".join(INTERPRETER_FLAGS)).encode()).hexdigest()


def _rss_bytes(pid: int) -> int:
    try:
        out = subprocess.run(["/bin/ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True, timeout=5)
        return int(out.stdout.strip() or 0) * 1024
    except (ValueError, OSError, subprocess.SubprocessError):
        return 0


class MacosSandboxExec:
    name = "macos-sandbox-exec"
    interpreter_flags = INTERPRETER_FLAGS

    def __init__(self):
        self.version = f"sandbox-exec deny-by-default, macOS {platform.mac_ver()[0]}"
        self.profile_hash = profile_hash()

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
        """Prove the confinement on this machine. `canary_dir` is a folder under the operator's home (the state
        folder): one canary goes there, one in the user's temp folder and one in `/private/tmp`."""
        if not self.available():
            return SelfTest(False, detail="sandbox-exec is not available on this machine")
        canary_dir = Path(canary_dir)
        canary_dir.mkdir(parents=True, exist_ok=True)
        canary = canary_dir / "canary"
        canary.write_text("canary\n")
        scratch = Path(tempfile.mkdtemp(prefix="sandbox-self-test-"))
        temp_canary = scratch / "temp-canary"
        temp_canary.write_text("canary\n")
        tmp_canary = Path(PRIVATE_TMP) / f"p10-sandbox-canary-{os.getpid()}"
        listener = socket.socket()
        try:
            tmp_canary.write_text("canary\n")
            listener.bind(("127.0.0.1", 0))
            listener.listen(8)
            port = listener.getsockname()[1]
            results = {}
            for label in ("sandboxed", "control"):
                out, outside = scratch / label / "out", scratch / label / "outside"
                out.mkdir(parents=True)
                outside.mkdir(parents=True)
                command = [sys.executable, *INTERPRETER_FLAGS, str(PROBE), _real(out), _real(canary), str(port),
                           _real(outside), _real(temp_canary), _real(tmp_canary)]
                if label == "sandboxed":
                    self.run(command, readable=[PROBE.parent], output=out, listable=(PROBE.parent.parent,))
                else:
                    subprocess.run(command, env=CLEAN_ENV, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
                try:
                    results[label] = json.loads((out / "probe.json").read_text())
                except (OSError, ValueError):
                    results[label] = {}
        except OSError as error:
            return SelfTest(False, detail=f"the self-test could not be set up: {type(error).__name__}")
        finally:
            listener.close()
            tmp_canary.unlink(missing_ok=True)
            shutil.rmtree(scratch, ignore_errors=True)
        ok = results["sandboxed"] == EXPECTED_SANDBOXED and results["control"] == EXPECTED_CONTROL
        return SelfTest(ok, results["sandboxed"], results["control"],
                        "" if ok else "the sandbox did not behave as record p10-deny-by-default-parser-sandbox says")
