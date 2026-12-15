"""Signed run manifests.

A manifest records what ran and under which conditions (the factory setup
commit, candidate and version, sandbox runtime, image digest, isolation level,
network policy, model, harness hash, machine class) plus the results and the
ledger head. The operator's key signs it. At L1 this is evidence of what ran,
not proof that the machine is trustworthy (evaluation procedure, 14 Dec).

Signing uses `ssh-keygen -Y` with an Ed25519 key (docs/decisions/0004), so a
verifier needs nothing but OpenSSH.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
from pathlib import Path

NAMESPACE = "factory-run-manifest"
SIGNER_ID = "operator@factory"
KEY_NAME = "operator_ed25519"


def _isolated_env() -> dict:
    # An operator's SSH agent (for example a password manager) may intercept
    # ssh-keygen and wait for a prompt. Signing uses the file key only.
    return {k: v for k, v in os.environ.items() if k != "SSH_AUTH_SOCK"}


def _run(cmd: list[str], **kw) -> str:
    return subprocess.run(cmd, check=True, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                          env=_isolated_env(), timeout=30, **kw).stdout.strip()


class OperatorKey:
    def __init__(self, key_dir: Path):
        self.key_dir = Path(key_dir)
        self.private = self.key_dir / KEY_NAME
        self.public = self.key_dir / f"{KEY_NAME}.pub"
        self.allowed_signers = self.key_dir / "allowed_signers"

    def ensure(self) -> "OperatorKey":
        if not self.private.exists():
            self.key_dir.mkdir(parents=True, exist_ok=True)
            _run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", SIGNER_ID, "-f", str(self.private)])
        if not self.allowed_signers.exists():
            self.allowed_signers.write_text(f"{SIGNER_ID} {self.public.read_text().strip()}\n")
        return self

    def fingerprint(self) -> str:
        return _run(["ssh-keygen", "-l", "-f", str(self.public)]).split()[1]


def sign(path: Path, key: OperatorKey) -> Path:
    _run(["ssh-keygen", "-Y", "sign", "-q", "-f", str(key.private), "-n", NAMESPACE, str(path)])
    return Path(f"{path}.sig")


def verify(path: Path, signature: Path, allowed_signers: Path) -> bool:
    with Path(path).open("rb") as data:
        result = subprocess.run(
            ["ssh-keygen", "-Y", "verify", "-f", str(allowed_signers), "-I", SIGNER_ID, "-n", NAMESPACE,
             "-s", str(signature)],
            stdin=data, capture_output=True, env=_isolated_env(), timeout=30,
        )
    return result.returncode == 0


MEASUREMENTS_PATHSPEC = "docs/measurements"


def git_state(repo: Path) -> dict:
    try:
        commit = _run(["git", "-C", str(repo), "rev-parse", "HEAD"])
        # Records written by an earlier session in the same `make all` are
        # outputs, not changes to the factory, so they do not count.
        dirty = bool(_run(["git", "-C", str(repo), "status", "--porcelain", "--", ".",
                           f":(exclude){MEASUREMENTS_PATHSPEC}"]))
    except (subprocess.CalledProcessError, FileNotFoundError):
        return {"commit": "unknown", "dirty": True}
    return {"commit": commit, "dirty": dirty}


def machine_class() -> dict:
    def sysctl(name: str) -> str:
        try:
            return _run(["sysctl", "-n", name])
        except (subprocess.CalledProcessError, FileNotFoundError):
            return "unknown"

    memory = sysctl("hw.memsize")
    return {
        "os": platform.system(),
        "os_version": platform.mac_ver()[0] or platform.release(),
        "arch": platform.machine(),
        "chip": sysctl("machdep.cpu.brand_string"),
        "cpus": sysctl("hw.ncpu"),
        "memory_gb": round(int(memory) / 2**30) if memory.isdigit() else "unknown",
        "python": platform.python_version(),
    }


def hash_tree(root: Path) -> str:
    """Hash of every file's relative path and bytes, in sorted order."""
    digest = hashlib.sha256()
    root = Path(root)
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def write_signed(manifest: dict, path: Path, key: OperatorKey) -> tuple[Path, Path]:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return path, sign(path, key)
