"""Host side of the cell network: config, subnet allocation, firewall marker, netstat parsing, script dry run."""

import json
import subprocess

import pytest

from factory import host_firewall
from factory import host_ports

pytestmark = pytest.mark.unit

CONFIG = host_firewall.load()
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
    assert f"{{ {CONFIG.cell_subnets_v4}, {CONFIG.cell_subnets_v6} }}" in rules
    assert f"port {{ {CONFIG.gateway_port}, {CONFIG.broker_port} }}" in rules
    assert f"port {CONFIG.dns_sink_port} " in rules
    assert "block return in log quick on ! lo0 from <factory_cells> to any" in rules
    link_local = f"from {CONFIG.link_local_v6} to {CONFIG.link_local_v6}"
    lines = rules.splitlines()
    block = next(i for i, line in enumerate(lines)
                 if line.startswith(f"block return in log on {CONFIG.cell_bridge_group} ") and link_local in line)
    assert "quick" not in lines[block]
    for bridge in CONFIG.non_cell_bridges:
        # Not quick, so the last match decides: a bridge that is not the factory's gets its pass after the block.
        passes = [i for i, line in enumerate(lines) if line.startswith(f"pass in on {bridge} ") and link_local in line]
        assert passes and min(passes) > block


def test_script_dry_run_changes_nothing_and_needs_no_root():
    for command in ("install", "uninstall"):
        result = script(command, "--dry-run")
        assert result.returncode == 0, result.stderr
        planned = [line for line in result.stdout.splitlines() if line.startswith("+ ")]
        assert planned, f"{command} --dry-run printed no plan"
    install = script("install", "--dry-run").stdout
    assert f"-a {CONFIG.pf_anchor} -f" in install and "pfctl -E" in install
    assert "/etc/pf.conf" not in "\n".join(l for l in install.splitlines() if l.startswith("+ "))
