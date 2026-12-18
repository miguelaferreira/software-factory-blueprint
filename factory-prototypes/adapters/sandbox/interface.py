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
NETWORK_NONE = "none"  # CellSpec.network: no interface but loopback (gate cells, P14)
NETWORK_EGRESS = "egress"  # CellSpec.network: the runtime's own NAT network, for build cells only (0044)
SOURCE_DATE_EPOCH = "SOURCE_DATE_EPOCH"  # build arg: the one timestamp a reproducible image carries


@dataclass(frozen=True)
class Mount:
    source: str
    target: str
    read_only: bool = True


@dataclass(frozen=True)
class HostPorts:
    """The factory's services on the operator host: the only ports a cell may reach."""
    tcp: tuple[int, ...]
    udp: tuple[int, ...]


DEFAULT_MAX_OUTPUT = 20000


@dataclass(frozen=True)
class ExecResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False
    # 0038: `run` keeps the last `max_output` bytes of each stream; what it dropped, and a hash of all of it.
    dropped_bytes: int = 0
    output_sha256: str = ""
    output_bytes: int = 0


@dataclass(frozen=True)
class NetworkInfo:
    name: str
    subnet: str
    # Where the cell reaches the factory services (the host, or a relay).
    host_ip: str
    # The source address the host services see for this run's traffic: the
    # cell subnet when the cell connects directly, loopback behind a relay.
    peer_subnet: str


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
    # The cell's root may make namespaces and mounts for the processes it starts (0052: a fresh world per test
    # process). Gate cells for test jobs only; what the root starts keeps no capability.
    nested_namespaces: bool = False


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

    def build_image(self, context: str, containerfile: str, tag: str, build_args: dict[str, str],
                    no_cache: bool = False) -> None:
        """Build `tag`. With SOURCE_DATE_EPOCH among the build args, every
        timestamp in the image (config, history, file times in layers) is set to
        it, so rebuilding the same inputs gives the same digest (B5)."""
        ...

    def image_digest(self, ref: str) -> str: ...

    def create_network(self, name: str, labels: dict[str, str], ports: HostPorts, image: str) -> NetworkInfo:
        """An isolated network for one run. `ports` are the only host ports its
        cells may reach; `image` is the factory's cell image, for any helper the
        runtime needs on that network (Podman's relay)."""
        ...

    def delete_network(self, name: str) -> None: ...

    def start_cell(self, spec: CellSpec) -> str: ...

    def state(self, cell: str) -> str: ...

    def logs(self, cell: str) -> str: ...

    def has_host_bridge(self) -> bool:
        """Whether cells sit on a host bridge the host firewall must cover (E1)."""
        ...

    def host_bridge(self, net: NetworkInfo) -> str:
        """The host interface that carries the run's network, once a cell is attached
        to it; "" when the runtime has none (a relay stands between, as on Podman)."""
        ...

    def exec(self, cell: str, argv: list[str], user: str = "0") -> str:
        """Run a command in a running cell from outside it (Z1). Returns stdout; raises on failure."""
        ...

    def run(self, cell: str, argv: list[str], user: str, timeout_s: float, max_output: int = DEFAULT_MAX_OUTPUT) -> ExecResult:
        """Like exec, but a failing command is a result, not an error (0024: the test command).
        On timeout the client is stopped and `timed_out` is set; the caller bounds the command
        inside the cell as well (`timeout`), since stopping the client does not stop it. Only the last `max_output`
        bytes of each stream are held (0038); the result says how much was dropped and hashes everything."""
        ...

    def kill(self, cell: str) -> None: ...

    def remove(self, cell: str) -> None: ...

    def memory_bytes(self, cell: str) -> int | None: ...

    def list_cells(self, label_value: str) -> list[str]: ...

    def list_networks(self, label_value: str) -> list[str]: ...

    def host_processes(self, cell: str) -> list[str]: ...

    def other_leftovers(self, label_value: str) -> dict[str, list[str]]:
        """Runtime-specific resources still carrying the label (volumes, pods...)."""
        ...
