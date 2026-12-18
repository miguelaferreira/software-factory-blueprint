"""Static-analysis contract for G1 (capability: format, lint and types for one ecosystem).

An adapter says which files are its ecosystem's source, which commands run in the gate cell with
the configuration taken from the gate store, and how to read what they printed. It never runs
anything itself: the gate runner starts the commands in a gate cell with no network. A second
ecosystem (P15) is a second adapter.
"""

from __future__ import annotations

from typing import Protocol

STORE_MOUNT = "/store"  # where the gate store is mounted, read-only, in a gate cell
TOOLS_MOUNT = "/tools"  # where the factory's tool environment for the ecosystem is mounted in G1's cell (0044)
BASE_PATH = "/usr/local/bin:/usr/bin:/bin"


class StaticAnalyzer(Protocol):
    name: str
    ecosystem: str

    def is_source(self, path: str) -> bool:
        """Whether `path` is a file of this ecosystem that the tools check."""
        ...

    def steps(self, files: list[str], timeout_s: int) -> list[dict]:
        """Commands for the gate cell: {"name", "argv", "timeout_s"}. Configuration comes from
        STORE_MOUNT only, and every file is named, so no exclude rule can skip one."""
        ...

    def env(self) -> dict[str, str]:
        """The variables that put the tools of TOOLS_MOUNT on the steps' path."""
        ...

    def findings(self, step: dict) -> list[tuple[str, str, str]]:
        """(code, location, message) for a finished step; empty if it passed."""
        ...

    def test_count(self, output: str) -> int | None:
        """How many tests the repository's test command says it ran, or None if it says nothing."""
        ...

    def tool_versions(self) -> dict[str, str]: ...
