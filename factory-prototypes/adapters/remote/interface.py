"""Git remote contract (capability: the place a merge is enforced).

The remote refuses every update of the protected branch that is not a signed merge from the factory's
merge identity. At L1 a local bare repository with a pre-receive hook stands in for the git host; P9
checks which real hosts can do the same without a premium tier. What a host must provide is listed
in `requirements` so P9 has the list.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from p14.gitutil import Scratch


class GitRemote(Protocol):
    name: str
    requirements: tuple[str, ...]

    @property
    def url(self) -> str: ...

    def protect(self, branch: str, allowed_signers: Path) -> None:
        """From now on only signed merges by a key in `allowed_signers` update `branch`."""
        ...

    def tip(self, branch: str) -> str:
        """The commit `branch` points at; raises if there is none."""
        ...

    def push(self, scratch: Scratch, commit: str, branch: str) -> tuple[bool, str]:
        """Update `branch` to `commit`, the way any pusher would. (accepted, remote's message)."""
        ...
