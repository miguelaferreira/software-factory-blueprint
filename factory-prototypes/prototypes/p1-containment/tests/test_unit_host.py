"""Host side of the cell network: config, subnet allocation, firewall marker, netstat parsing, script dry run."""

import ipaddress
import json
import subprocess
from types import SimpleNamespace

import pytest

from adapters.sandbox.apple_container import adapter as apple_adapter
from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
from adapters.sandbox.interface import CellSpec
from factory import events as ev
from factory import host_firewall
from factory.ledger import Ledger
from factory.orchestrator import ControlPlane
from factory import host_ports

pytestmark = pytest.mark.unit

CONFIG = host_firewall.load()
CELL = "fpc-unit"
IMAGE = "factory-p1-cell:unit"
NETWORK = "fpn-unit"
NETSTAT_TCP = """Active Internet connections (including servers)
Proto Recv-Q Send-Q  Local Address          Foreign Address        (state)          rxbytes      txbytes  rhiwat  shiwat          process:pid    state  options
tcp4       0      0  *.5000                 *.*                    LISTEN                 0            0  131072  131072    ControlCenter:666    00100 00000006
tcp4       0      0  127.0.0.1.8484         *.*                    LISTEN                 0            0  131072  131072         keybase:900    00100 00000006
tcp4       0      0  192.168.1.20.50000     17.1.1.1.443           ESTABLISHED            0            0  131072  131072         someapp:901    00100 00000006
"""
NETSTAT_UDP = """Active Internet connections (including servers)
Proto Recv-Q Send-Q  Local Address          Foreign Address        (state)          rxbytes      txbytes  rhiwat  shiwat          process:pid    state  options
udp4       0      0  *.5353                 *.*                                   304772300         8130  786896    9216 Brave Browser He:90881  00100 00000204
udp4       0      0  *.*                    *.*                                           0            0  786896    9216    wifivelocityd:28350  00080 00000000
"""


def test_every_run_subnet_sits_inside_the_pools():
    import ipaddress
    v4_pool = ipaddress.ip_network(CONFIG.cell_subnets_v4)
    v6_pool = ipaddress.ip_network(CONFIG.cell_subnets_v6)
    for index in range(CONFIG.pool_size()):
        v4, v6 = CONFIG.run_subnets(index)
        assert ipaddress.ip_network(v4).subnet_of(v4_pool) and ipaddress.ip_network(v6).subnet_of(v6_pool)
    with pytest.raises(LookupError):
        CONFIG.run_subnets(CONFIG.pool_size())


def test_marker_states(tmp_path):
    marker = tmp_path / "marker.json"
    assert host_firewall.marker_status(CONFIG, marker_path=marker).state == host_firewall.STATE_MISSING
    marker.write_text(json.dumps({"anchor": CONFIG.pf_anchor, "config_sha256": "old", "script_sha256": "old"}))
    assert host_firewall.marker_status(CONFIG, marker_path=marker).state == host_firewall.STATE_STALE
    marker.write_text(json.dumps({"anchor": CONFIG.pf_anchor,
                                  "config_sha256": host_firewall.sha256(host_firewall.CONFIG_PATH),
                                  "script_sha256": host_firewall.sha256(host_firewall.SCRIPT_PATH)}))
    assert host_firewall.marker_status(CONFIG, marker_path=marker).state == host_firewall.STATE_INSTALLED


def test_netstat_parsing_keeps_listeners_and_drops_the_rest():
    tcp = host_ports.parse_netstat(NETSTAT_TCP, "tcp")
    udp = host_ports.parse_netstat(NETSTAT_UDP, "udp")
    assert [(e.port, e.bind, e.process) for e in tcp] == [(5000, "*", "ControlCenter"), (8484, "127.0.0.1", "keybase")]
    assert [(e.port, e.process) for e in udp] == [(5353, "Brave Browser He")]
    assert [e.port for e in host_ports.reachable_candidates(tcp + udp)] == [5000, 5353]


def script(*args):
    return subprocess.run(["bash", str(host_firewall.SCRIPT_PATH), *args], capture_output=True, text=True)


def test_script_rules_follow_the_config():
    rules = script("rules").stdout
    assert f"port {{ {CONFIG.gateway_port}, {CONFIG.broker_port} }}" in rules
    assert f"port {CONFIG.dns_sink_port} " in rules
    assert f"port {CONFIG.test_dns_sink_port} " in rules
    assert "block return in log quick on ! lo0 from <factory_cells> to any" in rules
    assert f"{{ {CONFIG.cell_subnets_v4}, {CONFIG.cell_subnets_v6}, {CONFIG.cell_link_local_v6} }}" in rules


def test_script_matches_the_cell_bridges_by_name_whatever_the_source():
    rules = script("rules").stdout.splitlines()
    table = next(i for i, line in enumerate(rules) if line.startswith("table <factory_cells>"))
    bridge_rules = [i for i, line in enumerate(rules) if " on { " in line]
    assert len(bridge_rules) == 4 and min(bridge_rules) > table
    block = rules[bridge_rules[-1]]
    assert block.startswith("block return in log quick on { ") and block.endswith(" all label \"factory-bridge-block\"")
    names = block.split("{ ", 1)[1].split(" }", 1)[0].split()
    assert names == CONFIG.cell_bridges()
    assert all("from any" in rules[i] for i in bridge_rules[:-1])


def test_script_dry_run_changes_nothing_and_needs_no_root():
    for command in ("install", "uninstall"):
        result = script(command, "--dry-run")
        assert result.returncode == 0, result.stderr
        planned = [line for line in result.stdout.splitlines() if line.startswith("+ ")]
        assert planned, f"{command} --dry-run printed no plan"
    install = script("install", "--dry-run").stdout
    assert f"-a {CONFIG.pf_anchor} -f" in install and "pfctl -E" in install
    assert "/etc/pf.conf" not in "\n".join(l for l in install.splitlines() if l.startswith("+ "))


# A cell MAC suffix, and the link-local address Linux derives from a MAC (EUI-64), as
# seen in a cell: fe:65:34:3e:be:31 became fe80::fc65:34ff:fe3e:be31 (the
# universal/local bit of the first byte flips, ff:fe goes in the middle).
SAMPLE_MAC_SUFFIX = (0x3E, 0xBE, 0x31)
OBSERVED_MAC = "fe65343ebe31"
OBSERVED_LINK_LOCAL = "fe80::fc65:34ff:fe3e:be31"


def eui64_link_local(mac: bytes) -> ipaddress.IPv6Address:
    interface_id = bytes([mac[0] ^ 0x02, mac[1], mac[2], 0xFF, 0xFE, mac[3], mac[4], mac[5]])
    return ipaddress.IPv6Address(bytes.fromhex("fe80000000000000") + interface_id)


def test_cell_macs_yield_link_local_addresses_in_the_firewalls_cell_table():
    assert CONFIG.derived_link_local() == CONFIG.cell_link_local_v6
    assert eui64_link_local(bytes.fromhex(OBSERVED_MAC)) == ipaddress.IPv6Address(OBSERVED_LINK_LOCAL)
    mac = CONFIG.cell_mac()
    assert mac.startswith(CONFIG.cell_mac_prefix + ":") and len(mac.split(":")) == 6
    table = ipaddress.IPv6Network(CONFIG.cell_link_local_v6)
    assert eui64_link_local(bytes.fromhex(mac.replace(":", ""))) in table
    assert eui64_link_local(CONFIG.prefix_bytes() + bytes(SAMPLE_MAC_SUFFIX)) in table
    assert eui64_link_local(bytes.fromhex(OBSERVED_MAC)) not in table


def test_apple_container_cells_get_a_mac_under_the_prefix(monkeypatch):
    calls = []
    monkeypatch.setattr(apple_adapter, "_cli", lambda *args, **kw: calls.append(args))
    AppleContainerRuntime().start_cell(CellSpec(name=CELL, image=IMAGE, network=NETWORK, command=[]))
    (args,) = calls
    network = args[args.index("--network") + 1]
    assert network.startswith(f"{NETWORK},mac={CONFIG.cell_mac_prefix}:")


# E1: a cell on a bridge outside the firewall's range is refused when the firewall is required.
IN_RANGE = f"{CONFIG.cell_bridge_prefix}{CONFIG.cell_bridge_first}"
BELOW_RANGE = f"{CONFIG.cell_bridge_prefix}{CONFIG.cell_bridge_first - 1}"
ABOVE_RANGE = f"{CONFIG.cell_bridge_prefix}{CONFIG.cell_bridge_last + 1}"
RUN, HOST_IP = "p1-unit", "192.168.208.1"


def test_bridge_range_is_inclusive_and_nothing_else_is_in_it():
    assert CONFIG.bridge_in_range(IN_RANGE)
    assert CONFIG.bridge_in_range(f"{CONFIG.cell_bridge_prefix}{CONFIG.cell_bridge_last}")
    assert not CONFIG.bridge_in_range(BELOW_RANGE)
    assert not CONFIG.bridge_in_range(ABOVE_RANGE)
    assert not CONFIG.bridge_in_range("")


class _Runtime:
    def __init__(self, has_bridge: bool):
        self._has = has_bridge

    def has_host_bridge(self) -> bool:
        return self._has


def _plane(tmp_path, required: bool, has_bridge: bool = True):
    plane = ControlPlane.__new__(ControlPlane)
    plane.config = SimpleNamespace(require_host_firewall=required)
    plane.runtime = _Runtime(has_bridge)
    plane.ledger = Ledger(tmp_path / "ledger.jsonl")
    return plane


@pytest.mark.parametrize("required, allowed", [(True, False), (False, True)])
def test_a_bridge_outside_the_range_is_refused_when_required_and_logged_either_way(tmp_path, required, allowed):
    plane = _plane(tmp_path, required)
    net = SimpleNamespace(host_ip=HOST_IP)
    assert plane._bridge_allowed(RUN, CELL, net, ABOVE_RANGE) is allowed
    (event,) = plane.ledger.events(run=RUN, kind=ev.KIND_BRIDGE_OUT_OF_RANGE)
    assert (event["data"]["bridge"], event["data"]["required"]) == (ABOVE_RANGE, required)
    assert plane._bridge_allowed(RUN, CELL, net, IN_RANGE)
    assert len(plane.ledger.events(run=RUN, kind=ev.KIND_BRIDGE_OUT_OF_RANGE)) == 1


def test_a_runtime_without_host_bridges_is_never_refused(tmp_path):
    plane = _plane(tmp_path, required=True, has_bridge=False)
    assert plane._bridge_allowed(RUN, CELL, SimpleNamespace(host_ip=HOST_IP), "")
    assert plane.ledger.events(run=RUN, kind=ev.KIND_BRIDGE_OUT_OF_RANGE) == []
