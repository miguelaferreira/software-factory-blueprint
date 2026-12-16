"""The protected gate store and the gate-set version.

The store is a directory outside every product repository, holding the gate policy, the G1
tool configurations and the per-repository test commands. Cells that read it (gate cells)
get it mounted read-only; agent cells never see it. Its owner is Z1.

The gate-set version is one hash over the store's files and the gate runner's own code, so a
change to either invalidates every earlier gate result (the third key of a result).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path

from factory.test_command import TestCommand
from p14.policy import Policy

PACKAGE_DIR = Path(__file__).resolve().parent
ROOT = PACKAGE_DIR.parents[3]
RUNNER_FILES = (*sorted(PACKAGE_DIR.glob("*.py")), *sorted((ROOT / "adapters" / "static_analysis").rglob("*.py")),
                *sorted((ROOT / "adapters" / "remote").rglob("*.py")), ROOT / "shared" / "gate" / "gate_run.py",
                ROOT / "shared" / "gate" / "lock" / "requirements.lock", ROOT / "shared" / "gate" / "Containerfile")
SOURCE_STORE = PACKAGE_DIR.parent.parent / "gate-store"
POLICY_FILE = "policy.json"
REPOSITORIES_FILE = "repositories.json"
RUFF_CONFIG = "tools/ruff.toml"
MYPY_CONFIG = "tools/mypy.ini"


def tree_digest(files: dict[str, bytes]) -> str:
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode() + b"\0" + hashlib.sha256(files[name]).digest())
    return digest.hexdigest()


@dataclass(frozen=True)
class GateStore:
    root: Path

    @classmethod
    def install(cls, source: Path, destination: Path) -> "GateStore":
        """Copy the source store to its place and make it read-only (0444 files, 0555 directories).
        The agent's cell never mounts it, and a gate cell mounts it read-only."""
        if destination.exists():
            for path in [destination, *destination.rglob("*")]:
                path.chmod(0o755 if path.is_dir() else 0o644)
            shutil.rmtree(destination)
        shutil.copytree(source, destination)
        for path in sorted(destination.rglob("*"), reverse=True):
            path.chmod(0o555 if path.is_dir() else 0o444)
        destination.chmod(0o555)
        return cls(destination)

    def files(self) -> dict[str, bytes]:
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in sorted(self.root.rglob("*"))
                if p.is_file() and not p.is_symlink()}

    def read_only(self) -> bool:
        return all(not (os.lstat(p).st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
                   for p in [self.root, *self.root.rglob("*")])

    @property
    def policy(self) -> Policy:
        return Policy(json.loads((self.root / POLICY_FILE).read_text()))

    def test_command(self, repository: str) -> TestCommand:
        repositories = json.loads((self.root / REPOSITORIES_FILE).read_text())
        return TestCommand.from_json(repositories[repository]["test_command"])

    def test_commands(self) -> dict[str, TestCommand]:
        repositories = json.loads((self.root / REPOSITORIES_FILE).read_text())
        return {name: TestCommand.from_json(r["test_command"]) for name, r in repositories.items()}

    def gate_set_version(self) -> str:
        """sha256 over the store's files and the runner's code (RUNNER_FILES)."""
        runner = {p.relative_to(ROOT).as_posix(): p.read_bytes() for p in RUNNER_FILES if p.is_file()}
        digest = hashlib.sha256()
        digest.update(b"factory-gate-set-v1\0store\0" + tree_digest(self.files()).encode())
        digest.update(b"\0runner\0" + tree_digest(runner).encode())
        return digest.hexdigest()
