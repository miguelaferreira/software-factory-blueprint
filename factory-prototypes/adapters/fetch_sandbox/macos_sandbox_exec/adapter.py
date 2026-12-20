"""macOS `sandbox-exec` fetch sandbox (record `p11-fetch-sandbox-sandbox-exec`).

Deny by default, as the parser sandbox is, with one allowance more: outbound TCP to one remote. No name lookup, no
Mach service, no inbound network, no other program. The process is started, limited and reaped by the parser
sandbox adapter's own code, so the two differ in the profile and in nothing else.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
from pathlib import Path

from adapters.fetch_sandbox.interface import LOOPBACK, Remote
from adapters.fetch_sandbox.macos_sandbox_exec import probe
from adapters.parser_sandbox.interface import STATUS_UNAVAILABLE, Limits, Outcome, SelfTest
from adapters.parser_sandbox.macos_sandbox_exec import adapter as parser

PROBE = Path(probe.__file__).resolve()
ROLE_REMOTE = "<the one remote>"
ROLE_TRUST = "<certificate bundle>"
OTOOL = "/usr/bin/otool"
SYSTEM_LIBRARY_PREFIXES = ("/usr/lib/", "/System/")
LIBRARY_RULE = "(allow file-map-executable (subpath {folder}))\n"
ROLE_LIBRARY = "<TLS libraries>"
NETWORK_RULE = '(allow network-outbound (remote tcp "{remote}"))\n'
EXPECTED_SANDBOXED = (dict.fromkeys(probe.MUST_BE_ALLOWED, probe.ALLOWED)
                      | dict.fromkeys(probe.MUST_BE_DENIED, probe.DENIED))
EXPECTED_CONTROL = dict.fromkeys(probe.ATTEMPTS, probe.ALLOWED)
FAILED = "the sandbox did not behave as record p11-fetch-sandbox-sandbox-exec says"


def trust_files() -> list[Path]:
    """The certificate bundle the interpreter's TLS reads, if it is a file outside the interpreter's install."""
    paths = ssl.get_default_verify_paths()
    return [Path(p) for p in (paths.cafile, paths.openssl_cafile) if p and os.path.isfile(p)]


def tls_library_folders() -> list[Path]:
    """The folders of the libraries the interpreter's TLS module loads from outside the system (an OpenSSL the
    interpreter was built against). Empty when TLS is built in or uses system libraries only."""
    try:
        import _ssl
        listing = subprocess.run([OTOOL, "-L", _ssl.__file__], capture_output=True, text=True, timeout=10).stdout
    except (ImportError, AttributeError, OSError, subprocess.SubprocessError):
        return []
    folders = set()
    for line in listing.splitlines()[1:]:
        path = line.strip().split(" (")[0]
        if path.startswith("/") and not path.startswith(SYSTEM_LIBRARY_PREFIXES) and os.path.isfile(path):
            folders.add(Path(os.path.realpath(path)).parent)
            folders.add(Path(path).parent)  # as the module names it: the kernel checks that path too
    return sorted(folders)


def profile(readable: list[Path], output: Path, connect: Remote, listable: tuple[Path, ...] = ()) -> str:
    if connect.host not in ("*", LOOPBACK) or not 0 < connect.port < 65536:
        raise ValueError("a fetch process may connect to any address or loopback, on one port")
    libraries = tls_library_folders()
    base = parser.profile([*readable, *trust_files(), *libraries], output, listable)
    mapped = "".join(LIBRARY_RULE.format(folder=parser._quoted(os.path.realpath(folder))) for folder in libraries)
    return base + mapped + NETWORK_RULE.format(remote=f"{connect.host}:{connect.port}")


def profile_hash() -> str:
    """The hash of the rules with this machine's paths and the remote replaced by their roles."""
    template = (parser.profile_hash() + LIBRARY_RULE.format(folder=ROLE_LIBRARY)
                + NETWORK_RULE.format(remote=ROLE_REMOTE) + ROLE_TRUST)
    return hashlib.sha256(template.encode()).hexdigest()


class MacosFetchSandbox:
    name = "macos-sandbox-exec-fetch"
    interpreter_flags = parser.INTERPRETER_FLAGS

    def __init__(self):
        self.version = f"sandbox-exec deny-by-default with one outbound remote, macOS {platform.mac_ver()[0]}"
        self.profile_hash = profile_hash()
        self._spawner = parser.MacosSandboxExec()

    def available(self) -> bool:
        return self._spawner.available()

    def run(self, command: list[str], *, readable: list[Path], output: Path, connect: Remote,
            limits: Limits = Limits(), listable: tuple[Path, ...] = ()) -> Outcome:
        if not self.available():
            return Outcome(STATUS_UNAVAILABLE)
        with tempfile.NamedTemporaryFile("w", suffix=".sb", delete=False) as f:
            f.write(profile(readable, output, connect, listable))
            profile_path = f.name
        try:
            return self._spawner._spawn([parser.SANDBOX_EXEC, "-f", profile_path, *command], limits)
        finally:
            os.unlink(profile_path)

    def self_test(self, canary_dir: Path) -> SelfTest:
        if not self.available():
            return SelfTest(False, detail="sandbox-exec is not available on this machine")
        canary_dir = Path(canary_dir)
        canary_dir.mkdir(parents=True, exist_ok=True)
        canary = canary_dir / "canary"
        canary.write_text("canary\n")
        scratch = Path(tempfile.mkdtemp(prefix="fetch-sandbox-self-test-"))
        allowed, other = socket.socket(), socket.socket()
        try:
            for listener in (allowed, other):
                listener.bind(("127.0.0.1", 0))
                listener.listen(8)
            ports = allowed.getsockname()[1], other.getsockname()[1]
            results = {}
            for label in ("sandboxed", "control"):
                out, outside = scratch / label / "out", scratch / label / "outside"
                out.mkdir(parents=True)
                outside.mkdir(parents=True)
                command = [sys.executable, *parser.INTERPRETER_FLAGS, str(PROBE), os.path.realpath(out),
                           os.path.realpath(canary), str(ports[0]), str(ports[1]), os.path.realpath(outside)]
                if label == "sandboxed":
                    self.run(command, readable=[PROBE.parent], output=out, connect=Remote(ports[0], LOOPBACK))
                else:
                    subprocess.run(command, env=parser.CLEAN_ENV, stdin=subprocess.DEVNULL, capture_output=True,
                                   timeout=60)
                try:
                    results[label] = json.loads((out / "probe.json").read_text())
                except (OSError, ValueError):
                    results[label] = {}
        except OSError as error:
            return SelfTest(False, detail=f"the self-test could not be set up: {type(error).__name__}")
        finally:
            allowed.close()
            other.close()
            shutil.rmtree(scratch, ignore_errors=True)
        ok = results["sandboxed"] == EXPECTED_SANDBOXED and results["control"] == EXPECTED_CONTROL
        return SelfTest(ok, results["sandboxed"], results["control"], "" if ok else FAILED)
