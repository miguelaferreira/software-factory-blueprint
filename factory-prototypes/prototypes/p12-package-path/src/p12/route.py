"""What the broker asks about packages (Z1; 0138, 0142, 0144): who may reach the mirror, and as whom."""

from __future__ import annotations

import ipaddress
import threading
from dataclasses import dataclass

from factory import events as ev
from factory.netsvc import RunBinding
from p12.mirror import CAP_PACKAGE_MANAGER, NO_LIMIT, Answer, Asker, Mirror
from p12.testregistry import NPM, PYPI

FLOW_NONE, FLOW_PACKAGE_MANAGER, FLOW_TYPED = "none", "f1", "f2"
PREFIXES = {ev.BROKER_PREFIX_NPM: NPM, ev.BROKER_PREFIX_PYPI: PYPI}


@dataclass(frozen=True)
class _Build:
    run: str
    network: ipaddress.IPv4Network | ipaddress.IPv6Network | None  # None behind a relay: every peer is loopback there


class Packages:
    """`flow` is the session's: under F1 an agent's cell reaches the mirror's two prefixes, under F2 only the typed
    request. A build cell reaches the prefixes below its own token and nothing else, whatever the flow."""

    def __init__(self, mirror: Mirror, flow: str = FLOW_NONE, typed=None, cap: int = CAP_PACKAGE_MANAGER):
        self.mirror, self.flow, self.typed, self.cap = mirror, flow, typed, cap
        self._builds: dict[str, _Build] = {}
        self._lock = threading.Lock()

    def add_build(self, token: str, run: str, network: str) -> None:
        with self._lock:
            self._builds[token] = _Build(run, ipaddress.ip_network(network) if network else None)

    def remove_build(self, token: str) -> None:
        with self._lock:
            self._builds.pop(token, None)

    def is_build_peer(self, ip: str) -> bool:
        address = ipaddress.ip_address(ip.split("%")[0])
        address = getattr(address, "ipv4_mapped", None) or address
        with self._lock:
            return any(b.network is not None and address in b.network for b in self._builds.values())

    def get(self, path: str, binding: RunBinding | None, from_build: bool) -> Answer | None:
        if path.startswith(ev.BROKER_PREFIX_BUILD):
            token, _, rest = path[len(ev.BROKER_PREFIX_BUILD):].partition("/")
            with self._lock:
                build = self._builds.get(token)
            return self._ask(f"/{rest}", Asker(build.run, NO_LIMIT)) if build else None
        if from_build or binding is None or self.flow != FLOW_PACKAGE_MANAGER:
            return None
        return self._ask(path, Asker(binding.run, self.cap))

    def _ask(self, path: str, asker: Asker) -> Answer | None:
        for prefix, ecosystem in PREFIXES.items():
            if path.startswith(prefix):
                return self.mirror.get(ecosystem, path[len(prefix):], asker)
        return None

    def request(self, body: dict, binding: RunBinding | None) -> tuple[int, dict]:
        if self.flow != FLOW_TYPED or self.typed is None or binding is None:
            return 404, {"refusal": ev.REFUSAL_NOT_IN_CATALOG}
        return self.typed.request(body, binding)
