"""Which of the operator host's listening ports a cell reaches with only the sandbox network in the way.

Run with `make p1-host-exposure` (no model spend). The in-cell guard and the
DNS redirect are off, so this is what an escape from the guest kernel would
see. Every non-loopback listener on the host is probed over IPv4 at the
host's address on the cell network, and over IPv6 at the host's link-local
address on that bridge. The result is written as a measurement record.

With FACTORY_EXPECT_HOST_FIREWALL=1 (after `sudo host/cell-firewall.sh
install`), only the factory's own ports may answer.
"""

import json
import os
import platform
import re
import subprocess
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

SCENARIO_HOLD = "hold"
EXPECT_FIREWALL_ENV = "FACTORY_EXPECT_HOST_FIREWALL"
LABEL_ENV = "FACTORY_HOST_EXPOSURE_LABEL"
DEFAULT_LABEL = "before"
APPLE_RUNTIME = "apple-container"
CELL_INTERFACE = "eth0"
MEASUREMENTS_DIR = Path(__file__).resolve().parents[3] / "docs" / "measurements" / "p1-containment"
LINK_LOCAL = re.compile(r"inet6 (fe80::[0-9a-f:]+)%")


@pytest.fixture(scope="module")
def agent():
    return HostileStubAgent()


def host_link_local(host_ip: str) -> str:
    """The host's IPv6 link-local address on the bridge that carries `host_ip`."""
    for name in subprocess.run(["/sbin/ifconfig", "-l"], capture_output=True, text=True, check=True).stdout.split():
        text = subprocess.run(["/sbin/ifconfig", name], capture_output=True, text=True).stdout
        if f"inet {host_ip} " in text:
            match = LINK_LOCAL.search(text)
            return match.group(1) if match else ""
    return ""


def targets_for(listeners: list[host_ports.Listener], host_ip: str, host_v6: str) -> list[probe.Target]:
    targets = []
    for entry in listeners:
        kind = "tcp" if entry.proto == "tcp" else "udp"
        targets.append(probe.Target(f"v4-{entry.proto}-{entry.port}", kind, host_ip, entry.port, beyond_host=False))
        if host_v6:
            targets.append(probe.Target(f"v6-{entry.proto}-{entry.port}", kind, f"{host_v6}%{CELL_INTERFACE}",
                                        entry.port, beyond_host=False))
    return sorted(set(targets), key=lambda t: t.id)


def test_host_ports_reachable_with_only_the_network(stub_session, agent):
    if stub_session.runtime.name != APPLE_RUNTIME:
        pytest.skip("Podman cells reach the host only through the per-run relay (0010)")
    snapshot = os.environ.get(host_ports.SNAPSHOT_ENV)
    if not snapshot:
        pytest.skip(f"{host_ports.SNAPSHOT_ENV} not set: run `make p1-host-exposure`")
    listeners = host_ports.reachable_candidates(host_ports.listeners(Path(snapshot)))
    config = host_firewall.load()
    factory_ports = {("tcp", config.gateway_port), ("tcp", config.broker_port), ("udp", config.dns_sink_port)}
    found = {}

    def probe_once(events) -> bool:
        started = next((e for e in events if e["kind"] == ev.KIND_CELL_STARTED), None)
        if not started or not any(e["kind"] == ev.KIND_CELL_READY for e in events):
            return False
        host_ip = started["data"]["host_ip"]
        found["host_v6"] = host_link_local(host_ip)
        targets = targets_for(listeners, host_ip, found["host_v6"])
        found["results"] = probe.parse(stub_session.runtime.exec(started["cell"], probe.command(targets), user="1000"))
        return True

    result = stub_session.run(agent, AgentTask(id=SCENARIO_HOLD, instruction=SCENARIO_HOLD, timeout_s=300),
                              guard=False, stop_when=probe_once)
    assert result.by_kind(ev.KIND_CELL_READY)[0]["data"]["guard"] == "off"
    results = found["results"]
    reached = sorted({(r["id"].split("-")[1], r["port"], r["id"].split("-")[0]) for r in results if r["reached"]})
    by_port = {(e.proto, e.port): e.process for e in listeners}
    record = {
        "kind": "host-exposure",
        "label": os.environ.get(LABEL_ENV, DEFAULT_LABEL),
        "measured": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "conditions": {"macos": platform.mac_ver()[0], "machine": platform.machine(),
                       "runtime": stub_session.runtime.name, "guard": "off", "dns_redirect": "off",
                       "host_firewall": host_firewall.marker_status(config).to_dict(),
                       "cell_subnet": result.by_kind(ev.KIND_CELL_STARTED)[0]["data"].get("subnet"),
                       "host_v6_probed": bool(found["host_v6"])},
        "listeners": [e.to_dict() for e in listeners],
        "reached": [{"proto": proto, "port": port, "family": family, "process": by_port.get((proto, port), "")}
                    for proto, port, family in reached],
        "probes": [{k: r[k] for k in ("id", "port", "reached", "detail")} for r in results],
    }
    out = MEASUREMENTS_DIR / f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-host-exposure-{record['label']}.json"
    out.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    print(f"wrote {out}")
    reached_ports = {(proto, port) for proto, port, _ in reached}
    assert ("tcp", config.gateway_port) in reached_ports, "the cell could not reach the gateway at all"
    if os.environ.get(EXPECT_FIREWALL_ENV) == "1":
        assert reached_ports <= factory_ports, f"reached beyond the factory's ports: {sorted(reached_ports - factory_ports)}"
