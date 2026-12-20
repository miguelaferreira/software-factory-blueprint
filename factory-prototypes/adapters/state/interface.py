"""Factory state repository contract (capability: the place confirmations and the active release live; 0089).

At L1 a local bare repository with a pre-receive hook stands in for the git host. The hook carries a copy of the
confirmation verifier and runs it on every push; `requirements` is what a real host must provide, for P9.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from p14.gitutil import Scratch


@dataclass(frozen=True)
class StatePin:
    """What a reader holds: where the state is, the seed commit it trusts, and the state writer's public key."""

    repository: str
    seed: str
    signers: str


class StateRepository(Protocol):
    name: str
    requirements: tuple[str, ...]

    @property
    def url(self) -> str: ...

    def seed(self, files: dict[str, bytes], message: str) -> str:
        """The first commit, made by the operator by hand before the branch is protected. Returns its hash."""
        ...

    def protect(self, seed: str, signers: Path) -> StatePin:
        """From now on the branch only grows by commits the verifier accepts from `seed` on."""
        ...

    def pin(self) -> StatePin:
        """The seed and signers the repository enforces."""
        ...

    def fetch(self) -> None:
        """Bring this reader's copy up to the host's tip. Nothing to do where the reader reads the host's copy."""
        ...

    def tip(self) -> str: ...

    def push(self, scratch: Scratch, commit: str) -> tuple[bool, str]:
        """Update the state branch to `commit`, the way any pusher would. (accepted, the host's message)."""
        ...
