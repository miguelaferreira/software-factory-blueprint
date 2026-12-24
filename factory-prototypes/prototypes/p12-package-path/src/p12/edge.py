"""A build cell's way out: a guarded network of its own with one route, the broker's port (Z1; 0144)."""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from contextlib import contextmanager

from adapters.sandbox.interface import LABEL_KEY, HostPorts, SandboxRuntime
from factory import events as ev
from p12.route import Packages
from p15.envs import Route

LABEL = "p12"


class MirrorEdge:
    def __init__(self, runtime: SandboxRuntime, packages: Packages, broker_port: int, relay_image: str):
        self.runtime, self.packages, self.broker_port, self.relay_image = runtime, packages, broker_port, relay_image

    @contextmanager
    def open(self, name: str) -> Iterator[Route]:
        suffix, token = secrets.token_hex(4), secrets.token_hex(16)
        run = f"build-{name}-{suffix}"
        network = self.runtime.create_network(f"fpb-{suffix}", {LABEL_KEY: LABEL, "factory.run": run},
                                              HostPorts(tcp=(self.broker_port,), udp=()), self.relay_image)
        try:
            direct = network.peer_subnet == network.subnet
            self.packages.add_build(token, run, network.subnet if direct else "")
            yield Route(network.name, f"http://{network.host_ip}:{self.broker_port}{ev.BROKER_PREFIX_BUILD}{token}")
        finally:
            self.packages.remove_build(token)
            self.runtime.delete_network(network.name)
