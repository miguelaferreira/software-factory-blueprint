"""Environment contract (capability: one ecosystem's dependency environment from a hash-pinned lock; 0044).

An adapter validates a lock file's text in Z1 (stdlib, no network), says which files go into the build cell and which
commands the in-cell builder runs there, and how a built environment is mounted and found by tests.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

ENV_MOUNT = "/env"  # where a repository's environment is mounted, read-only, in gate cells and the agent's cell
TOOLS_MOUNT = "/tools"  # where the factory's tool environment is mounted in G1's cell
BUILD_INPUT = "/build/in"  # the build cell: validated lock (and manifest), read-only
BUILD_OUTPUT = "/build/out"  # the build cell: the environment being built


@dataclass(frozen=True)
class LockEntry:
    """One package a lock installs, with the archive hashes it accepts, in the form the registry adapter uses."""
    name: str
    version: str
    hashes: tuple[str, ...]


class EnvironmentBuilder(Protocol):
    name: str
    registry: str  # the registry adapter that serves this ecosystem's packages (0138)
    ecosystem: str
    lock_file: str  # the lock's file name in a repository of this ecosystem
    manifest_file: str  # the manifest the installer also needs ("" for none)

    def validate(self, lock_text: str, manifest_text: str, allowlist: frozenset[str] | None) -> list[tuple[str, str]]:
        """(code, message) for everything in the lock Z1 refuses before any fetch; empty if the lock may be built.
        Without an allowlist only the lock's form is judged: the names are the catalogue's to judge (0145)."""
        ...

    def entries(self, lock_text: str) -> list[LockEntry]:
        """Every package of a lock `validate` passed, nested copies included."""
        ...

    def direct(self, lock_text: str, manifest_text: str) -> frozenset[str]:
        """The packages the repository asks for itself. Every package of the lock where the format doesn't say (0143)."""
        ...

    def packages(self, lock_text: str) -> dict[str, str]:
        """name -> version of every package a valid lock installs."""
        ...

    def inputs(self, lock_text: str, manifest_text: str) -> dict[str, bytes]:
        """The files Z1 writes into BUILD_INPUT: the lock, and a manifest reduced to what the installer needs."""
        ...

    def build_steps(self, mirror: str) -> list[list[str]]:
        """Commands for the in-cell builder: install from BUILD_INPUT into BUILD_OUTPUT, every archive from the mirror
        at this address (0144). No scripts, no source builds."""
        ...

    def range_ok(self, wanted: str) -> bool:
        """A plain version range in the form this ecosystem's manifest takes; "" is any version."""
        ...

    def resolve_inputs(self, lock_text: str, manifest_text: str, name: str, wanted: str) -> dict[str, bytes]:
        """BUILD_INPUT for resolving the lock again with one more direct package, or another range of one it has (0142)."""
        ...

    def resolve_steps(self, mirror: str) -> list[list[str]]:
        """Commands that resolve in a build cell with the ecosystem's own resolver. Nothing is installed or run."""
        ...

    def resolved(self, output: Path, lock_text: str, manifest_text: str, name: str, wanted: str) -> tuple[str, str]:
        """(the new lock, the new manifest) from what the steps left. The caller validates both. Raises ValueError."""
        ...

    def mounts(self) -> list[tuple[str, str]]:
        """(path inside the built environment, mount target in a cell), read-only, besides the environment itself."""
        ...

    def test_env(self, root: str) -> dict[str, str]:
        """Variables that make an environment mounted at `root` visible to a test or tool process."""
        ...
