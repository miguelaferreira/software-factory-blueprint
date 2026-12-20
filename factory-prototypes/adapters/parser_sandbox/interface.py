"""Parser-sandbox contract (capability: a confined process for parsers of hostile bytes; record
`p10-transform-sandbox-sandbox-exec`).

An adapter runs one command with no network, no writes outside one output folder, no reads of the operator's files
beyond what it is told, no other programs, and limits on CPU, memory and time. It can test itself, and callers must
not run anything when that test fails.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

STATUS_OK = "ok"
STATUS_FAILED = "failed"  # the command ended with a non-zero status
STATUS_WALL = "wall-limit"
STATUS_CPU = "cpu-limit"
STATUS_MEMORY = "memory-limit"
STATUS_UNAVAILABLE = "sandbox-unavailable"


@dataclass(frozen=True)
class Limits:
    cpu_seconds: int = 20
    wall_seconds: float = 30.0
    memory_bytes: int = 1 << 30
    open_files: int = 64


@dataclass(frozen=True)
class Outcome:
    status: str
    returncode: int = -1
    cpu_seconds: float = 0.0
    wall_seconds: float = 0.0
    max_rss_bytes: int = 0


@dataclass(frozen=True)
class SelfTest:
    passed: bool
    sandboxed: dict = field(default_factory=dict)
    control: dict = field(default_factory=dict)
    detail: str = ""


class ParserSandbox(Protocol):
    name: str
    version: str
    profile_hash: str  # changes when the confinement rules change; goes into every measurement's conditions

    def run(self, command: list[str], *, readable: list[Path], output: Path, limits: Limits,
            listable: tuple[Path, ...] = ()) -> Outcome:
        """Run `command` confined. `readable` are the only files and folders under the operator's home it may read;
        `listable` are folders whose entries it may list without reading what is in them (import roots); `output` is
        the only folder it may write."""
        ...

    def self_test(self, canary_dir: Path) -> SelfTest:
        """Prove the confinement on this machine, with a positive control run outside it. `canary_dir` is a folder
        under the operator's home where one of the files the sandbox must hide is put."""
        ...
