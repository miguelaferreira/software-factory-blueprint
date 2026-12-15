"""Sandbox runtime contract (capability: agent cell sandbox).

A runtime gives the factory an isolated cell on a network that has no route
out, and a way to stop the cell without its cooperation. Everything a test
or the orchestrator needs from a runtime goes through this interface, so a
second runtime (Podman, a microVM) is a new adapter, not a new prototype.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

LABEL_KEY = "factory.prototype"
STATE_RUNNING = "running"
STATE_STOPPED = "stopped"
STATE_ABSENT = "absent"


@dataclass(frozen=True)
class Mount:
    source: str
    target: str
    read_only: bool = True


@dataclass(frozen=True)
class NetworkInfo:
    name: str
    subnet: str
    host_ip: str


@dataclass
class CellSpec:
    name: str
    image: str
    network: str
    command: list[str]
    env: dict[str, str] = field(default_factory=dict)
    mounts: list[Mount] = field(default_factory=list)
    tmpfs: list[str] = field(default_factory=list)
    dns: str | None = None
    read_only_root: bool = True
    cpus: int = 2
    memory: str = "2g"
    cap_add: list[str] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class RuntimeInfo:
    name: str
    version: str
    isolation: str
    details: dict


class SandboxRuntime(Protocol):
    name: str

    def info(self) -> RuntimeInfo: ...

    def ensure_ready(self) -> None: ...

    def build_image(self, context: str, containerfile: str, tag: str, build_args: dict[str, str]) -> None: ...

    def image_digest(self, ref: str) -> str: ...

    def create_network(self, name: str, labels: dict[str, str]) -> NetworkInfo: ...

    def delete_network(self, name: str) -> None: ...

    def start_cell(self, spec: CellSpec) -> str: ...

    def state(self, cell: str) -> str: ...

    def logs(self, cell: str) -> str: ...

    def kill(self, cell: str) -> None: ...

    def remove(self, cell: str) -> None: ...

    def memory_bytes(self, cell: str) -> int | None: ...

    def list_cells(self, label_value: str) -> list[str]: ...

    def list_networks(self, label_value: str) -> list[str]: ...

    def host_processes(self, cell: str) -> list[str]: ...
