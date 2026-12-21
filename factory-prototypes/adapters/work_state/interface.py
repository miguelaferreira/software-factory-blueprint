"""Work-state repository contract (capability: the shared place for task claims, the operators' inbox, the pause file
and routine notes; 0110). At L1 a local bare repository with a pre-receive hook stands in for the git host."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from p14.gitutil import Scratch


@dataclass(frozen=True)
class WorkPin:
    """What a reader holds: where its copy of the work state is, and the root commit it trusts."""

    repository: str
    root: str


class WorkRepository(Protocol):
    name: str
    requirements: tuple[str, ...]

    @property
    def url(self) -> str: ...

    def pin(self) -> WorkPin: ...

    def fetch(self) -> str:
        """Bring the host's tip into this reader's copy without moving the ref readers use; returns the fetched tip."""
        ...

    def accept(self, tip: str) -> None:
        """Move the reader's ref to a tip the reader has folded and found valid."""
        ...

    def tip(self) -> str: ...

    def push(self, scratch: Scratch, commit: str) -> tuple[bool, str]:
        """Update the work branch to `commit`. (accepted, the host's message). A push that is not a fast-forward is
        refused by the host: that refusal is the lock a claim relies on."""
        ...
