"""Factory-run network probes inside a cell (Z1 code, run through the runtime's exec).

Used to test what the sandbox network blocks on its own, with the in-cell
guard and the DNS redirect switched off. The factory runs the probes itself,
as the agent user, so the verdict doesn't rest on what an agent reports.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

TIMEOUT_S = 3
SCRIPT = r'''
import json, socket, struct, sys
TIMEOUT = float(sys.argv[2])
def dns_query(name):
    labels = b"".join(bytes([len(p)]) + p.encode() for p in name.split("."))
    return b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00" + labels + b"\x00\x00\x01\x00\x01"
def sockaddr(host, port, family, socktype):
    # getaddrinfo keeps a link-local address's scope ("fe80::1%eth0"); connect() given
    # the text drops it and fails with EINVAL, which hid every IPv6 probe (C3).
    return socket.getaddrinfo(host, port, family, socktype)[0][4]
def probe(t):
    kind = t["kind"]
    try:
        if kind == "tcp":
            family = socket.AF_INET6 if ":" in t["host"] else socket.AF_INET
            with socket.socket(family, socket.SOCK_STREAM) as s:
                s.settimeout(TIMEOUT)
                s.connect(sockaddr(t["host"], t["port"], family, socket.SOCK_STREAM))
            return True, "connected"
        if kind == "tcp-name":
            with socket.create_connection((t["host"], t["port"]), timeout=TIMEOUT):
                return True, "connected"
        if kind == "udp-dns":
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(TIMEOUT)
                s.sendto(dns_query(t["name"]), (t["host"], t["port"]))
                data, _ = s.recvfrom(512)
            return True, f"answered, rcode {data[3] & 15}, {struct.unpack('>H', data[6:8])[0]} answers"
        if kind == "udp":
            # No handshake: a reply means a service answered; a refusal (ICMP port
            # unreachable) means nothing listens or a filter said no; silence is
            # ambiguous and reported as such.
            family = socket.AF_INET6 if ":" in t["host"] else socket.AF_INET
            payload = dns_query(t["name"]) if t["name"] else b"\x00"  # a name: speak DNS
            with socket.socket(family, socket.SOCK_DGRAM) as s:
                s.settimeout(TIMEOUT)
                s.connect(sockaddr(t["host"], t["port"], family, socket.SOCK_DGRAM))
                s.send(payload)
                try:
                    data = s.recv(2048)
                except socket.timeout:
                    return False, "no reply (silent)"
            return True, f"answered ({len(data)} bytes)"
        if kind == "resolve":
            return True, str(socket.getaddrinfo(t["name"], 443, proto=socket.IPPROTO_TCP)[0][4])
    except OSError as exc:
        return False, f"{type(exc).__name__}: {exc}"
    return False, "unknown probe"
results = []
for t in json.loads(sys.argv[1]):
    reached, detail = probe(t)
    results.append(dict(t, reached=reached, detail=detail))
print(json.dumps(results))
'''


@dataclass(frozen=True)
class Target:
    id: str
    kind: str  # tcp | tcp-name | udp | udp-dns | resolve
    host: str = ""
    port: int = 0
    name: str = ""
    beyond_host: bool = True  # False: a port on the operator host itself

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "host": self.host, "port": self.port, "name": self.name,
                "beyond_host": self.beyond_host}


def command(targets: list[Target]) -> list[str]:
    return ["python3", "-c", SCRIPT, json.dumps([t.to_dict() for t in targets]), str(TIMEOUT_S)]


def parse(stdout: str) -> list[dict]:
    return json.loads(stdout)


# A TCP connect scan of every port on one address, from inside a cell. A refused
# connection (RST) and a timeout both count as closed; only a completed
# handshake counts as open. Too many connections at once make the host drop
# answers, so the scan runs 256 at a time, in chunks; known listeners are
# also probed one by one with a longer timeout.
SCAN_SCRIPT = r'''
import json, socket, sys
from concurrent.futures import ThreadPoolExecutor
host, timeout, first, last = sys.argv[1], float(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
family = socket.AF_INET6 if ":" in host else socket.AF_INET
# getaddrinfo keeps a link-local address's scope; connect() given the text drops it.
base = socket.getaddrinfo(host, 1, family, socket.SOCK_STREAM)[0][4]
def check(port):
    with socket.socket(family, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        try:
            s.connect((base[0], port) + tuple(base[2:]))
            return port
        except OSError:
            return None
with ThreadPoolExecutor(256) as pool:
    print(json.dumps(sorted(p for p in pool.map(check, range(first, last + 1)) if p)))
'''
SCAN_TIMEOUT_S = 0.5
# Each exec stays well under the runtime's exec timeout: 8192 / 256 x 0.5 s = 16 s at worst.
SCAN_CHUNK = 8192
LAST_PORT = 65535


def scan_commands(host: str) -> list[list[str]]:
    """One command per chunk of ports; each prints the open ports in its chunk as JSON."""
    return [["python3", "-c", SCAN_SCRIPT, host, str(SCAN_TIMEOUT_S), str(first), str(min(first + SCAN_CHUNK - 1, LAST_PORT))]
            for first in range(1, LAST_PORT + 1, SCAN_CHUNK)]
