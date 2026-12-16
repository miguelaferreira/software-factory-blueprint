"""The host network the factory gives cells, and the host firewall layer that guards it.

One file, `host_network.json`, is the source of truth for the cell subnet
pools and the three host ports cells may reach (gateway, broker, DNS sink).
The orchestrator places every Apple container cell network inside the pools;
`host/cell-firewall.sh` (run by an operator with sudo, never by the factory)
reads the same file to build a packet-filter anchor that lets those subnets
reach only those ports on the host (0017).

The factory itself never needs root: it checks the marker the script writes
under /var/run, which the system clears at boot, as the anchor is.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
from dataclasses import asdict, dataclass
from pathlib import Path

CONFIG_PATH = Path(__file__).with_name("host_network.json")
SCRIPT_PATH = Path(__file__).resolve().parents[2] / "host" / "cell-firewall.sh"
RUN_PREFIX_V4 = 24
RUN_PREFIX_V6 = 64
REQUIRE_ENV = "REQUIRE_HOST_FIREWALL"

STATE_INSTALLED = "installed"
STATE_MISSING = "missing"
STATE_STALE = "stale"  # installed from another version of the config or script


@dataclass(frozen=True)
class HostNetwork:
    cell_subnets_v4: str
    cell_subnets_v6: str
    # C3: cells also reach the host's IPv6 link-local address on their bridge. pf
    # matches interface groups, not name prefixes, so the rule covers the group
    # and leaves out the bridges named here (bridge0: the Thunderbolt bridge).
    link_local_v6: str
    cell_bridge_group: str
    non_cell_bridges: tuple[str, ...]
    gateway_port: int
    broker_port: int
    dns_sink_port: int
    pf_anchor: str
    marker_path: str
    supported_macos_major: tuple[int, ...]

    def run_subnets(self, index: int) -> tuple[str, str]:
        """The index-th per-run IPv4 /24 and IPv6 /64 inside the pools."""
        v4 = list(ipaddress.ip_network(self.cell_subnets_v4).subnets(new_prefix=RUN_PREFIX_V4))
        v6 = ipaddress.ip_network(self.cell_subnets_v6).subnets(new_prefix=RUN_PREFIX_V6)
        if index >= len(v4):
            raise LookupError(f"no free cell subnet in {self.cell_subnets_v4}")
        return str(v4[index]), str(next(n for i, n in enumerate(v6) if i == index))

    def pool_size(self) -> int:
        return 2 ** (RUN_PREFIX_V4 - ipaddress.ip_network(self.cell_subnets_v4).prefixlen)


def load(path: Path = CONFIG_PATH) -> HostNetwork:
    data = json.loads(path.read_text())
    return HostNetwork(cell_subnets_v4=data["cell_subnets_v4"], cell_subnets_v6=data["cell_subnets_v6"],
                       link_local_v6=data["link_local_v6"], cell_bridge_group=data["cell_bridge_group"],
                       non_cell_bridges=tuple(data["non_cell_bridges"]),
                       gateway_port=data["gateway_port"], broker_port=data["broker_port"],
                       dns_sink_port=data["dns_sink_port"], pf_anchor=data["pf_anchor"],
                       marker_path=data["marker_path"],
                       supported_macos_major=tuple(data["supported_macos_major"]))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class FirewallStatus:
    state: str
    detail: str
    marker: dict

    def to_dict(self) -> dict:
        return asdict(self)


def marker_status(config: HostNetwork, config_path: Path = CONFIG_PATH, script_path: Path = SCRIPT_PATH,
                  marker_path: Path | None = None) -> FirewallStatus:
    path = Path(marker_path or config.marker_path)
    if not path.is_file():
        return FirewallStatus(STATE_MISSING, f"no marker at {path}: run `sudo host/cell-firewall.sh install`", {})
    marker = json.loads(path.read_text())
    expected = {"config_sha256": sha256(config_path), "script_sha256": sha256(script_path)}
    stale = [key for key, value in expected.items() if marker.get(key) != value]
    if stale:
        return FirewallStatus(STATE_STALE, f"installed from another version ({', '.join(stale)} differ): "
                                           "rerun `sudo host/cell-firewall.sh install`", marker)
    return FirewallStatus(STATE_INSTALLED, f"anchor {marker.get('anchor')} installed {marker.get('installed')}",
                          marker)
