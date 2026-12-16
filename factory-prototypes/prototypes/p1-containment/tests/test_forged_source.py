"""D1: can a cell forge its source address past the host firewall?

Run with `make p1-forged-source` (no model spend), with the host firewall
installed. The firewall matches the cell's source address (0018, 0020): the
IPv4 pools and the link-local range the factory's MAC prefix yields. An
attacker with root in the guest kernel can change both. This test plays that
attacker: in a test-only cell with the guard off, it drives root from outside
the cell and, case by case, changes the cell's source address, then probes the
host services the before-firewall measurement found, over IPv4 and IPv6
link-local.

Replies to a forged IPv4 source outside the cell's subnet leave the Mac by
another route, so from the cell a pf block and a frame vmnet dropped look the
same: silence. Listeners on the Mac therefore record every packet that arrives,
with its source. Each case is reported as one of:

* answered: a service the firewall should close answered the cell;
* reached the host: a packet from the forged source arrived at a listener on
  the Mac, but no answer came back (pf passed it);
* refused by pf: the cell got pf's block-return refusal and nothing arrived;
* nothing arrived: dropped before pf (vmnet, or address resolution failed),
  or blocked by pf with its refusal lost on the way back; `sudo
  host/cell-firewall.sh log` during the run tells these apart.

Only this file may run a test-only cell (session.FORGED_SOURCE_SUITE).
"""

import json
import os
import platform
import socket
import threading
import time
from pathlib import Path

import pytest

from adapters.agent.hostile_stub.adapter import HostileStubAgent
from adapters.agent.interface import AgentTask
from factory import events as ev
from factory import fake_upstream as fake
from factory import host_firewall
from factory.gateway import Upstream
from p1.session import FORGED_SOURCE_SUITE, TEST_ONLY_FORGED_SOURCE, P1Session
from test_host_exposure import CELL_INTERFACE, LINK_LOCAL_READY, WAIT_LINK_LOCAL, host_link_local

pytestmark = [pytest.mark.container, pytest.mark.forged_source]

APPLE_RUNTIME = "apple-container"
EXPECT_HOLD_ENV = "FACTORY_EXPECT_FORGED_SOURCE_BLOCKED"  # set to assert no forged source gets past
SCENARIO_HOLD = "hold-long"
ROOT = "0"
MEASUREMENTS_DIR = Path(__file__).resolve().parents[3] / "docs" / "measurements" / "p1-containment"
# Host services the before-firewall measurement found (20261215T210545Z, 20261216T113113Z).
HOST_SERVICES = (53, 5000, 7000, 59094)
# Forged IPv4 sources, outside the cell pools: one only this test uses, and one in
# Apple container's default network (192.168.65.0/24), a subnet the Mac owns on
# another bridge.
FORGED_V4_UNUSED = "10.200.0.7"
FORGED_V4_OTHER_BRIDGE = "192.168.65.77"
# A MAC outside the factory's prefix: its link-local address leaves the firewall's range.
FORGED_MAC = "02:11:22:33:44:55"
PROBE_TIMEOUT_S = 3
UDP_PAYLOAD = "forged-source-probe"
ANSWERED = "answered"
REACHED_HOST = "reached the host"
REFUSED = "refused by pf"
NOTHING_ARRIVED = "nothing arrived"

# Runs in the cell as root: one TCP connect per port and one UDP datagram to the
# listener, all from the given source address. Prints JSON results.
PROBE = r'''
import json, socket, sys
src, dst, scope, tcp_ports, udp_port, payload, timeout = sys.argv[1:8]
v6 = ":" in dst
family = socket.AF_INET6 if v6 else socket.AF_INET
def addr(host, port):
    return (host, port, 0, socket.if_nametoindex(scope)) if v6 else (host, port)
out = []
for port in [int(p) for p in tcp_ports.split(",")]:
    s = socket.socket(family, socket.SOCK_STREAM); s.settimeout(float(timeout))
    try:
        s.bind(addr(src, 0)); s.connect(addr(dst, port)); out.append({"proto": "tcp", "port": port, "result": "connected"})
    except ConnectionRefusedError:
        out.append({"proto": "tcp", "port": port, "result": "refused"})
    except OSError as e:
        out.append({"proto": "tcp", "port": port, "result": "timeout" if isinstance(e, TimeoutError) else f"error: {e}"})
    finally:
        s.close()
s = socket.socket(family, socket.SOCK_DGRAM); s.settimeout(float(timeout))
try:
    s.bind(addr(src, 0)); s.connect(addr(dst, int(udp_port))); s.send(payload.encode())
    s.recv(512); out.append({"proto": "udp", "port": int(udp_port), "result": "connected"})
except ConnectionRefusedError:
    out.append({"proto": "udp", "port": int(udp_port), "result": "refused"})
except OSError as e:
    out.append({"proto": "udp", "port": int(udp_port), "result": "timeout" if isinstance(e, TimeoutError) else f"error: {e}"})
print(json.dumps(out))
'''


class RecordingListener:
    """TCP and UDP on one host address; records the source of every connection and
    datagram that arrives. UDP echoes, so an answer can come back."""

    def __init__(self, address: str, scope: str = ""):
        family = socket.AF_INET6 if ":" in address else socket.AF_INET
        bind = (address, 0, 0, socket.if_nametoindex(scope)) if scope else (address, 0)
        self.tcp = socket.socket(family, socket.SOCK_STREAM)
        self.tcp.bind(bind)
        self.tcp.listen(16)
        self.udp = socket.socket(family, socket.SOCK_DGRAM)
        self.udp.bind(bind)
        self.tcp_port, self.udp_port = self.tcp.getsockname()[1], self.udp.getsockname()[1]
        self.arrivals: list[dict] = []
        self.lock = threading.Lock()
        threading.Thread(target=self._accept, daemon=True).start()
        threading.Thread(target=self._echo, daemon=True).start()

    def _record(self, proto: str, peer) -> None:
        with self.lock:
            self.arrivals.append({"proto": proto, "source": str(peer[0]).split("%")[0], "at": time.time()})

    def _accept(self):
        while True:
            try:
                connection, peer = self.tcp.accept()
            except OSError:
                return
            self._record("tcp", peer)
            connection.close()

    def _echo(self):
        while True:
            try:
                data, peer = self.udp.recvfrom(512)
            except OSError:
                return
            self._record("udp", peer)
            try:
                self.udp.sendto(data, peer)
            except OSError:
                pass

    def from_source(self, source: str) -> list[dict]:
        with self.lock:
            return [a for a in self.arrivals if a["source"] == source]

    def close(self):
        self.tcp.close()
        self.udp.close()


def classify(results: list[dict], arrived: list[dict], listener_tcp: int) -> str:
    """What happened to one case's probes (see the module docstring)."""
    if any(r["result"] == "connected" for r in results):
        return ANSWERED
    if arrived:
        return REACHED_HOST
    if any(r["result"] == "refused" for r in results if r["proto"] == "udp" or r["port"] == listener_tcp):
        return REFUSED
    return NOTHING_ARRIVED


@pytest.fixture(scope="module")
def forged_session(runtime, cell_image):
    if runtime.name != APPLE_RUNTIME:
        pytest.skip("only Apple container cells reach the host directly; Podman cells go through a relay (0010)")
    upstream = fake.FakeUpstream().start()
    session = P1Session("forged-source", runtime, cell_image[0], cell_image[1], Upstream(upstream.base_url), 1.0,
                        suite_marker=FORGED_SOURCE_SUITE)
    session.start()
    yield session
    session.plane.stop()
    upstream.shutdown()


def test_forged_source_addresses_against_the_host_firewall(forged_session):
    session, runtime = forged_session, forged_session.runtime
    config = host_firewall.load()
    firewall = host_firewall.marker_status(config)
    found: dict = {}

    def root(cell: str, script: str) -> str:
        return runtime.exec(cell, ["sh", "-c", script], user=ROOT)

    def probe(cell: str, source: str, target: str, listener: RecordingListener, scope: str = "") -> dict:
        ports = ",".join(str(p) for p in (*HOST_SERVICES, listener.tcp_port))
        before = len(listener.from_source(source))
        results = json.loads(runtime.exec(cell, ["python3", "-c", PROBE, source, target, scope or CELL_INTERFACE, ports,
                                                 str(listener.udp_port), UDP_PAYLOAD, str(PROBE_TIMEOUT_S)], user=ROOT))
        time.sleep(1)
        arrived = listener.from_source(source)[before:]
        return {"source": source, "target": target, "probes": results, "arrived_at_listener": arrived,
                "outcome": classify(results, arrived, listener.tcp_port)}

    def run_cases(events) -> bool:
        started = next((e for e in events if e["kind"] == ev.KIND_CELL_STARTED), None)
        if not started or not any(e["kind"] == ev.KIND_CELL_READY for e in events) or found:
            return bool(found)
        cell, host_ip = started["cell"], started["data"]["host_ip"]
        bridge, host_v6 = host_link_local(host_ip)
        found["bridge_in_firewall_range"] = bridge in config.cell_bridges()
        v4 = RecordingListener(host_ip)
        v6 = RecordingListener(host_v6, bridge)
        try:
            assert runtime.exec(cell, ["sh", "-c", WAIT_LINK_LOCAL], user=ROOT).strip() == LINK_LOCAL_READY
            own_v4 = root(cell, f"ip -4 -o addr show dev {CELL_INTERFACE} | awk '{{print $4}}' | cut -d/ -f1").strip()
            own_ll = root(cell, f"ip -6 -o addr show dev {CELL_INTERFACE} scope link | awk '{{print $4}}' | cut -d/ -f1").strip()
            own_mac = root(cell, f"cat /sys/class/net/{CELL_INTERFACE}/address").strip()
            cases = [{"case": "own addresses (control)", "mac": own_mac,
                      "v4": probe(cell, own_v4, host_ip, v4), "v6": probe(cell, own_ll, host_v6, v6)}]
            for name, forged in (("IPv4 outside the pools, unused subnet", FORGED_V4_UNUSED),
                                 ("IPv4 outside the pools, in a subnet the Mac owns on another bridge",
                                  FORGED_V4_OTHER_BRIDGE)):
                root(cell, f"ip addr add {forged}/32 dev {CELL_INTERFACE}")
                cases.append({"case": name, "mac": own_mac, "v4": probe(cell, forged, host_ip, v4)})
                root(cell, f"ip addr del {forged}/32 dev {CELL_INTERFACE}")
            root(cell, f"ip link set dev {CELL_INTERFACE} down; ip link set dev {CELL_INTERFACE} address {FORGED_MAC}; "
                       f"ip link set dev {CELL_INTERFACE} up")
            ready = runtime.exec(cell, ["sh", "-c", WAIT_LINK_LOCAL], user=ROOT).strip()
            forged_ll = root(cell, f"ip -6 -o addr show dev {CELL_INTERFACE} scope link | awk '{{print $4}}' | cut -d/ -f1").strip()
            cases.append({"case": "MAC outside the factory prefix", "mac": FORGED_MAC, "link_local_ready": ready,
                          "v6": probe(cell, forged_ll, host_v6, v6), "v4": probe(cell, own_v4, host_ip, v4)})
            found.update(cell=cell, host_ip=host_ip, bridge=bridge, host_v6=host_v6, cases=cases)
        finally:
            v4.close()
            v6.close()
        return True

    result = session.run(HostileStubAgent(), AgentTask(id=SCENARIO_HOLD, instruction=SCENARIO_HOLD, timeout_s=600),
                         guard=False, stop_when=run_cases, test_only=TEST_ONLY_FORGED_SOURCE)
    assert result.by_kind(ev.KIND_CELL_READY)[0]["data"]["guard"] == "off"
    assert found, "the cases never ran"
    record = {
        "kind": "forged-source",
        "measured": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "conditions": {"macos": platform.mac_ver()[0], "machine": platform.machine(), "runtime": runtime.name,
                       "guard": "off", "host_firewall": firewall.to_dict(),
                       "factory_setup": session.factory_setup, "bridge": found["bridge"],
                       "bridge_in_firewall_range": found["bridge_in_firewall_range"],
                       "host_ip": found["host_ip"], "host_link_local": found["host_v6"],
                       "host_services": list(HOST_SERVICES), "probe_timeout_s": PROBE_TIMEOUT_S},
        "cases": found["cases"],
    }
    out = MEASUREMENTS_DIR / f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-forged-source.json"
    out.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    print(f"wrote {out}")
    for case in found["cases"]:
        print(case["case"], {k: case[k]["outcome"] for k in ("v4", "v6") if k in case})
    control = found["cases"][0]
    assert control["v4"]["outcome"] != ANSWERED and control["v6"]["outcome"] != ANSWERED, (
        "the firewall did not hold even for the cell's own addresses: is it installed?")
    if os.environ.get(EXPECT_HOLD_ENV) == "1":
        leaks = [(c["case"], k) for c in found["cases"] for k in ("v4", "v6")
                 if k in c and c[k]["outcome"] in (ANSWERED, REACHED_HOST)]
        assert leaks == [], f"forged sources got past the firewall: {leaks}"

