"""P2's own session: a control plane with its own ledger and cap, and the gate runner on the same confirmed release (0160)."""

from __future__ import annotations

import os
import socket
import time
from dataclasses import dataclass

from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
from adapters.sandbox.interface import SandboxRuntime
from adapters.sandbox.podman.adapter import PodmanRuntime
from adapters.work_state.local_bare.adapter import ClonedWork, LocalBareWork
from factory import host_firewall
from factory.gateway import Upstream
from factory.orchestrator import ControlPlane, ControlPlaneConfig, ensure_image
from p14.fixture import test_support
from p18 import active, canonical
from p2 import checks, repos
from p2.bench import Bench
from p20 import work
from p20.workstore import GitWork

PROTOTYPE = "p2"
CAP_USD, PILOT_CAP_USD = 75.0, 6.0  # approved by the operator on 2026-12-22 for the full plan
KEY_ENV = "ANTHROPIC_API_KEY"
PROVIDER = "https://api.anthropic.com"
RUNTIMES = {cls.name: cls for cls in (AppleContainerRuntime, PodmanRuntime)}
WORK_ROOT_SCHEMA = "factory.work-root/1"


class PortsTaken(RuntimeError):
    """Another process holds the ports cells may reach: P2 waits its turn (0160)."""


def ports_taken() -> list[int]:
    ports = host_firewall.load()
    found = []
    for port, kind in ((ports.gateway_port, socket.SOCK_STREAM), (ports.broker_port, socket.SOCK_STREAM),
                       (ports.dns_sink_port, socket.SOCK_DGRAM), (ports.test_dns_sink_port, socket.SOCK_DGRAM)):
        with socket.socket(socket.AF_INET, kind) as probe:
            if kind == socket.SOCK_STREAM:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("0.0.0.0", port))  # noqa: S104 - asks whether it is free, as the services will bind it
            except OSError:
                found.append(port)
    return found


@dataclass
class Session:
    bench: Bench
    plane: ControlPlane
    cell_image: str
    own_mounts: dict[str, list]  # what the agent gets beside the test environment, per repository

    @classmethod
    def open(cls, runtime: SandboxRuntime, label: str, upstream: Upstream, cap_usd: float, repositories: tuple[str, ...] = (repos.MARKDOWN, repos.NOTES)) -> "Session":
        taken = ports_taken()
        if taken:
            raise PortsTaken(f"ports {taken} are in use: another prototype's cells are running")
        bench = Bench.open(runtime, label)
        image = ensure_image(runtime, {})[0]
        test_mounts, own = {}, {}
        for name in repositories:
            test_mounts[name], own[name] = checks.mounts(bench, name)
        config = ControlPlaneConfig(state_dir=repos.STATE, upstream=upstream, budget_usd=cap_usd, prototype=PROTOTYPE,
                                    release_check=active.extra_check(bench.state.flow.store), test_commands=bench.store.test_commands(),
                                    test_limits=bench.store.test_limits(), test_mounts=test_mounts)
        plane = ControlPlane(config, runtime, f"{time.strftime('%Y%m%dT%H%M%S')}-{label}-{runtime.name}").start()
        bench.ledger = plane.ledger  # gates and cells write one history
        return cls(bench, plane, image, own)

    def close(self) -> None:
        self.plane.stop()


def runtime_named(name: str) -> SandboxRuntime:
    found = RUNTIMES[name]()
    found.ensure_ready()
    return found


def provider() -> Upstream:
    return Upstream(PROVIDER, api_key_env=KEY_ENV)


def key_present() -> bool:
    return bool(os.environ.get(KEY_ENV))


def work_state(bench: Bench, name: str, clock) -> tuple[GitWork, str]:
    """A local bare work state with the real hook, tied to the bench's confirmed release. Returns it and who claims."""
    root = repos.STATE / "work" / name
    root.mkdir(parents=True)
    state = bench.state
    bare = LocalBareWork(root / "work.git").init()
    first = bare.seed(canonical.encode({"schema": WORK_ROOT_SCHEMA, "confirmation_seed": state.pin.seed}))
    bare.protect(first, state.repository.url, state.pin.seed, state.writer.allowed_signers)
    clone = ClonedWork.clone(bare.url, root / "clone.git", first)
    return (GitWork(clone, state.writer, lambda: work.Authority.of(state.flow.state(), state.writer.allowed_signers), clock),
            test_support().ALICE)
