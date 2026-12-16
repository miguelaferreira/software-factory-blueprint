"""The operator host's listening sockets, read without root (`netstat -anv`).

Used to measure what a cell could reach on the host if only the sandbox
network stood in the way. Records service (process) names and ports only.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

WILDCARD = "*"
LOOPBACK_PREFIXES = ("127.", "::1")
PROTOCOLS = ("tcp", "udp")
LISTEN_STATE = "LISTEN"


@dataclass(frozen=True, order=True)
class Listener:
    proto: str  # tcp | udp
    port: int
    bind: str  # "*" or an address
    process: str

    @property
    def loopback_only(self) -> bool:
        return self.bind.startswith(LOOPBACK_PREFIXES)

    def to_dict(self) -> dict:
        return {"proto": self.proto, "port": self.port, "bind": self.bind, "process": self.process,
                "loopback_only": self.loopback_only}


def _split_address(local: str) -> tuple[str, int] | None:
    host, _, port = local.rpartition(".")
    if not port.isdigit():
        return None  # "*.*": a UDP socket with no local port
    return host, int(port)


def parse_netstat(text: str, proto: str) -> list[Listener]:
    """Rows of `netstat -anv -p <proto>`: TCP rows in LISTEN, UDP rows with a local port."""
    found = set()
    lines = text.splitlines()
    header = next((line for line in lines if line.startswith("Proto")), "")
    process_at = header.find("process:pid")
    for line in lines:
        fields = line.split()
        if len(fields) < 5 or not fields[0].startswith(proto):
            continue
        if proto == "tcp" and fields[5:6] != [LISTEN_STATE]:
            continue
        address = _split_address(fields[3])
        if address is None:
            continue
        process = ""
        if process_at >= 0:
            # The process column is right-aligned and may contain spaces ("Brave Browser He:90881").
            tail = line[max(0, process_at - 20):].split()
            named = [f for f in tail if ":" in f and f.rsplit(":", 1)[1].isdigit()]
            if named:
                start = line.find(named[0])
                head = line[:start].split()
                prefix = [w for w in head[-3:] if not w.isdigit() and not w.startswith("*") and "." not in w]
                process = " ".join(prefix + [named[0].rsplit(":", 1)[0]]).strip()
        found.add(Listener(proto, address[1], address[0], process))
    return sorted(found)


SNAPSHOT_ENV = "FACTORY_HOST_NETSTAT_DIR"


def listeners(snapshot_dir: Path) -> list[Listener]:
    """From `netstat -anv -p tcp|udp` snapshots taken by the shell (`make p1-host-exposure`).
    netstat started from Homebrew's Python prints nothing on this machine, so
    the snapshot is taken outside Python; it also keeps what the probe was based on."""
    out: list[Listener] = []
    for proto in PROTOCOLS:
        out += parse_netstat((snapshot_dir / f"netstat-{proto}.txt").read_text(), proto)
    return out


def reachable_candidates(all_listeners: list[Listener]) -> list[Listener]:
    """Listeners a cell could reach through the host's interface on the cell network."""
    return [entry for entry in all_listeners if not entry.loopback_only]
