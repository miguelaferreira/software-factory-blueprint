"""Fetch-sandbox contract (capability: a confined process that may reach the network and nothing else; record
`p11-fetch-sandbox-sandbox-exec`).

An adapter runs one command that may open outbound TCP connections to one remote, read the files it is told, and
write one output folder. It may not read the operator's files, look up names, reach system services, listen, or
start other programs. It can test itself, and callers must not fetch anything when that test fails.

This is a different capability from the parser sandbox, whose contract is "no network": the two are separate
interfaces so that no argument can give a parser the network.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from adapters.parser_sandbox.interface import Limits, Outcome, SelfTest

ANY_ADDRESS = "*"
LOOPBACK = "localhost"


@dataclass(frozen=True)
class Remote:
    """The one remote a fetch process may connect to: any address or loopback, on one TCP port."""
    port: int
    host: str = ANY_ADDRESS  # ANY_ADDRESS, or LOOPBACK for tests against local servers


class FetchSandbox(Protocol):
    name: str
    version: str
    profile_hash: str  # changes when the confinement rules change; goes into every measurement's conditions

    def run(self, command: list[str], *, readable: list[Path], output: Path, connect: Remote, limits: Limits,
            listable: tuple[Path, ...] = ()) -> Outcome:
        """Run `command` confined. `readable` are the only files and folders under the operator's home it may read;
        `listable` are import roots it may list; `output` is the only folder it may write; `connect` is the only
        remote it may open a connection to."""
        ...

    def self_test(self, canary_dir: Path) -> SelfTest:
        """Prove the confinement on this machine, with a positive control run outside it."""
        ...
