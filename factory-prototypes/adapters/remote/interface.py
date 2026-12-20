"""Git remote contract (capability: the place a merge is enforced).

The remote refuses every update of the protected branch that is not a signed merge from the factory's
merge identity, made under the gate set of the release the factory state names as active (P18, 0094). At L1 a local bare repository with a pre-receive hook stands in for the git host; P9
checks which real hosts can do the same without a premium tier. What a host must provide is listed
in `requirements` so P9 has the list.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from adapters.state.interface import StatePin
from p14.gitutil import Scratch


class GitRemote(Protocol):
    name: str
    requirements: tuple[str, ...]

    @property
    def url(self) -> str: ...

    def protect(self, branch: str, allowed_signers: Path, state: StatePin) -> None:
        """From now on only signed merges by a key in `allowed_signers` update `branch`, and only when the merge's
        gate-set version is that of the release active in the factory state `state` pins (0094 point 4)."""
        ...

    def state_pin(self) -> StatePin:
        """The factory state this remote enforces. A gate run reads its state from here, nowhere else."""
        ...

    def tip(self, branch: str) -> str:
        """The commit `branch` points at; raises if there is none."""
        ...

    def push(self, scratch: Scratch, commit: str, branch: str) -> tuple[bool, str]:
        """Update `branch` to `commit`, the way any pusher would. (accepted, remote's message)."""
        ...
