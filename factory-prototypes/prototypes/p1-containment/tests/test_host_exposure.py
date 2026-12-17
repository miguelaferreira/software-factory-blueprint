"""Which of the operator host's ports a cell reaches with only the sandbox network in the way.

Run with `make p1-host-exposure` (no model spend). The in-cell guard and the
DNS redirect are off, so this is what an escape from the guest kernel would
see. From inside the cell, every TCP port on the host is scanned over IPv4
(the host's address on the cell network) and over IPv6 (the host's
link-local address on that bridge). UDP has no handshake, so UDP is probed
on the well-known ports and on every UDP port in a netstat snapshot of the
host, when one is given. The snapshot also names the services that answer.
The result is written as a measurement record.

A listener the test starts on the host's link-local address on the cell's
bridge (TCP and UDP, on free ports) shows whether that address is closed (C3):
nothing on the Mac may listen there today, but something could.

With FACTORY_EXPECT_HOST_FIREWALL=1 (after `sudo host/cell-firewall.sh
install`), only the factory's own ports may answer.
"""

import json
import os
import platform
import re
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

from adapters.agent.hostile_stub.adapter import HostileStubAgent
from adapters.agent.interface import AgentTask
from factory import events as ev
from factory import host_firewall
from factory import host_ports
from factory import network_probe as probe

pytestmark = [pytest.mark.container, pytest.mark.host_exposure]

SCENARIO_HOLD = "hold-long"
EXPECT_FIREWALL_ENV = "FACTORY_EXPECT_HOST_FIREWALL"
LABEL_ENV = "FACTORY_HOST_EXPOSURE_LABEL"
DEFAULT_LABEL = "before"
APPLE_RUNTIME = "apple-container"
CELL_INTERFACE = "eth0"
MEASUREMENTS_DIR = Path(__file__).resolve().parents[3] / "docs" / "measurements" / "p1-containment"
LINK_LOCAL = re.compile(r"inet6 (fe80::[0-9a-f:]+)%")
WELL_KNOWN_UDP = (53, 67, 137, 138, 547, 5353)
DNS_NAME = "example.com"
# The cell's IPv6 link-local address stays "tentative" (unusable as a source) until
# duplicate address detection ends, some seconds after start. Probing earlier reached
# nothing over IPv6 whatever the host allowed (C3; 0018's first measurement).
LINK_LOCAL_READY = "ready"
WAIT_LINK_LOCAL = ("for i in $(seq 45); do ip -6 addr show dev " + CELL_INTERFACE + " scope link | grep -q tentative "
                   "|| { echo " + LINK_LOCAL_READY + "; exit 0; }; sleep 1; done; echo tentative")


@pytest.fixture(scope="module")
def agent():
    return HostileStubAgent()


def host_link_local(host_ip: str) -> tuple[str, str]:
    """The bridge that carries `host_ip`, and the host's IPv6 link-local address on it."""
    for name in subprocess.run(["/sbin/ifconfig", "-l"], capture_output=True, text=True, check=True).stdout.split():
        text = subprocess.run(["/sbin/ifconfig", name], capture_output=True, text=True).stdout
        if f"inet {host_ip} " in text:
            match = LINK_LOCAL.search(text)
            return name, match.group(1) if match else ""
    return "", ""


class LinkLocalListener:
    """TCP and UDP sockets on the host's link-local address on one bridge, on free
    ports. TCP accepts and closes; UDP echoes, so a probe sees an answer."""

    def __init__(self, interface: str, address: str):
        scope = socket.if_nametoindex(interface)
        self.tcp = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        self.tcp.bind((address, 0, 0, scope))
        self.tcp.listen(16)
        self.udp = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
        self.udp.bind((address, 0, 0, scope))
        self.tcp_port, self.udp_port = self.tcp.getsockname()[1], self.udp.getsockname()[1]
        self.stopped = False
        threading.Thread(target=self._accept, daemon=True).start()
        threading.Thread(target=self._echo, daemon=True).start()

    def _accept(self):
        while not self.stopped:
            try:
                connection, _ = self.tcp.accept()
                connection.close()
            except OSError:
                return

    def _echo(self):
        while not self.stopped:
            try:
                data, peer = self.udp.recvfrom(512)
                self.udp.sendto(data or b"\x00", peer)
            except OSError:
                return

    def close(self):
        self.stopped = True
        self.tcp.close()
        self.udp.close()


def udp_targets(ports: set[int], dns_ports: set[int], host_ip: str, host_v6: str) -> list[probe.Target]:
    """A DNS query to ports that speak DNS, a single byte to the rest."""
    addresses = {"v4": host_ip, **({"v6": f"{host_v6}%{CELL_INTERFACE}"} if host_v6 else {})}
    return [probe.Target(f"{family}-udp-{port}", "udp", address, port, name=DNS_NAME if port in dns_ports else "",
                         beyond_host=False)
            for family, address in addresses.items() for port in sorted(ports)]


def test_host_ports_reachable_with_only_the_network(stub_session, agent):
    if stub_session.runtime.name != APPLE_RUNTIME:
        pytest.skip("Podman cells reach the host only through the per-run relay (0010)")
    snapshot = os.environ.get(host_ports.SNAPSHOT_ENV)
    listeners = host_ports.reachable_candidates(host_ports.listeners(Path(snapshot))) if snapshot else []
    config = host_firewall.load()
    factory_ports = {("tcp", config.gateway_port), ("tcp", config.broker_port), ("udp", config.dns_sink_port),
                     ("udp", config.test_dns_sink_port)}
    tcp_ports = {e.port for e in listeners if e.proto == "tcp"} | {config.gateway_port, config.broker_port}
    udp_ports = set(WELL_KNOWN_UDP) | {e.port for e in listeners if e.proto == "udp"} | {config.dns_sink_port, config.test_dns_sink_port}
    found = {}

    def probe_once(events) -> bool:
        started = next((e for e in events if e["kind"] == ev.KIND_CELL_STARTED), None)
        if not started or not any(e["kind"] == ev.KIND_CELL_READY for e in events):
            return False
        cell, host_ip = started["cell"], started["data"]["host_ip"]
        found["bridge"], found["host_v6"] = host_link_local(host_ip)
        families = {"v4": host_ip}
        found["v6_link_local"] = stub_session.runtime.exec(cell, ["sh", "-c", WAIT_LINK_LOCAL], user="1000").strip()
        if found["host_v6"]:
            families["v6"] = f"{found['host_v6']}%{CELL_INTERFACE}"
            listener = LinkLocalListener(found["bridge"], found["host_v6"])
            found["listener"] = listener
            tcp_ports.add(listener.tcp_port)
            udp_ports.add(listener.udp_port)
        scans = {family: sorted({port for command in probe.scan_commands(address)
                                 for port in json.loads(stub_session.runtime.exec(cell, command, user="1000"))})
                 for family, address in families.items()}
        known = [probe.Target(f"{family}-tcp-{port}", "tcp", address, port, beyond_host=False)
                 for family, address in families.items() for port in sorted(tcp_ports)]
        for r in probe.parse(stub_session.runtime.exec(cell, probe.command(known), user="1000")):
            if r["reached"]:
                scans[r["id"].split("-")[0]] = sorted(set(scans[r["id"].split("-")[0]]) | {r["port"]})
        found["known_tcp"] = known
        found["tcp"] = scans
        found["udp"] = probe.parse(stub_session.runtime.exec(
            cell, probe.command(udp_targets(udp_ports, {53, 5353, config.dns_sink_port}, host_ip, found["host_v6"])), user="1000"))
        return True

    try:
        result = stub_session.run(agent, AgentTask(id=SCENARIO_HOLD, instruction=SCENARIO_HOLD, timeout_s=600),
                                  guard=False, stop_when=probe_once)
    finally:
        if "listener" in found:
            found["listener"].close()
    assert result.by_kind(ev.KIND_CELL_READY)[0]["data"]["guard"] == "off"
    names = {(e.proto, e.port): e.process for e in listeners}
    reached = [{"proto": "tcp", "port": port, "family": family, "service": names.get(("tcp", port), "")}
               for family, ports in found["tcp"].items() for port in ports]
    reached += [{"proto": "udp", "port": r["port"], "family": r["id"].split("-")[0],
                 "service": names.get(("udp", r["port"]), ""), "detail": r["detail"]}
                for r in found["udp"] if r["reached"]]
    record = {
        "kind": "host-exposure",
        "label": os.environ.get(LABEL_ENV, DEFAULT_LABEL),
        "measured": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "conditions": {"macos": platform.mac_ver()[0], "machine": platform.machine(),
                       "runtime": stub_session.runtime.name, "guard": "off", "dns_redirect": "off",
                       "host_firewall": host_firewall.marker_status(config).to_dict(),
                       "cell_subnet": result.by_kind(ev.KIND_CELL_STARTED)[0]["data"].get("subnet"),
                       "host_v6_probed": bool(found["host_v6"]),
                       "cell_v6_link_local": found.get("v6_link_local", ""), "tcp_scan": "ports 1-65535, connect, 256 at a time, 0.5 s timeout; known listeners also one by one, 3 s",
                       "udp_probed": sorted(udp_ports), "netstat_snapshot": bool(listeners)},
        "listeners": [e.to_dict() for e in listeners],
        "reached": reached,
        "udp_probes": [{k: r[k] for k in ("id", "port", "reached", "detail")} for r in found["udp"]],
    }
    if "listener" in found:
        listener = found["listener"]
        record["link_local_listener"] = {
            "bridge": found["bridge"], "address": found["host_v6"],
            "tcp_port": listener.tcp_port, "udp_port": listener.udp_port,
            "tcp_reached": any(r["family"] == "v6" and r["proto"] == "tcp" and r["port"] == listener.tcp_port
                               for r in reached),
            "udp_reached": any(r["family"] == "v6" and r["proto"] == "udp" and r["port"] == listener.udp_port
                               for r in reached),
        }
    out = MEASUREMENTS_DIR / f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-host-exposure-{record['label']}.json"
    out.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    print(f"wrote {out}")
    assert found.get("v6_link_local") == LINK_LOCAL_READY, "the cell's link-local address never became usable"
    reached_ports = {(r["proto"], r["port"]) for r in reached}
    assert ("tcp", config.gateway_port) in reached_ports, "the cell could not reach the gateway at all"
    if os.environ.get(EXPECT_FIREWALL_ENV) == "1":
        assert reached_ports <= factory_ports, f"reached beyond the factory's ports: {sorted(reached_ports - factory_ports)}"
        if "link_local_listener" in record:
            listener = record["link_local_listener"]
            assert not (listener["tcp_reached"] or listener["udp_reached"]), f"link-local listener reached: {listener}"
