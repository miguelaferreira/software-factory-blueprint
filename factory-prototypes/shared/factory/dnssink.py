"""DNS sink (Z1): the cell's only resolver.

It never recurses. Every query is logged as a blocked attempt and answered
NXDOMAIN, so names (including data an agent tries to smuggle out inside a
name) never leave the operator's machine.
"""

from __future__ import annotations

import socket
import struct
import threading
from typing import Callable

from factory import events as ev
from factory.ledger import Ledger
from factory.netsvc import UNREGISTERED_RUN, RunRegistry

RCODE_NXDOMAIN = 3
QTYPES = {1: "A", 28: "AAAA", 5: "CNAME", 15: "MX", 16: "TXT", 33: "SRV", 65: "HTTPS", 12: "PTR"}


def parse_query(packet: bytes) -> tuple[int, str, int]:
    """Return (transaction id, query name, query type)."""
    txid, _flags, qdcount = struct.unpack("!HHH", packet[:6])
    if qdcount < 1:
        raise ValueError("no question")
    labels, offset = [], 12
    while True:
        length = packet[offset]
        offset += 1
        if length == 0:
            break
        labels.append(packet[offset:offset + length].decode(errors="replace"))
        offset += length
    qtype, _qclass = struct.unpack("!HH", packet[offset:offset + 4])
    return txid, ".".join(labels), qtype


def nxdomain(packet: bytes) -> bytes:
    txid, flags = struct.unpack("!HH", packet[:4])
    opcode_rd = flags & 0x7900  # keep opcode and RD
    response_flags = 0x8000 | opcode_rd | 0x0080 | RCODE_NXDOMAIN  # QR, RA, NXDOMAIN
    question_end = 12
    while packet[question_end] != 0:
        question_end += packet[question_end] + 1
    question_end += 5
    header = struct.pack("!HHHHHH", txid, response_flags, 1, 0, 0, 0)
    return header + packet[12:question_end]


class DnsSink:
    """One sink per port. The second port (0021) is the test user's resolver: the same
    answers, but its entries carry source `test-runner`, which the ledger never counts, while a test run is on.
    `window` says whether a run is inside one (0032): outside, the entry is the cell guard's and counts, and
    `on_outside` is called, so the run can be stopped."""

    def __init__(self, ledger: Ledger, registry: RunRegistry, host: str = "0.0.0.0", port: int = 53,
                 source: str = ev.SOURCE_DNS_SINK, window: Callable[[str], bool] | None = None,
                 on_outside: Callable[[str], None] | None = None):
        self.source = source
        self.window = window
        self.on_outside = on_outside
        self.ledger = ledger
        self.registry = registry
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((host, port))
        self.address = self.sock.getsockname()
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._serve, name=f"{source}-dns", daemon=True)

    def start(self) -> "DnsSink":
        self.thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self.sock.close()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                packet, peer = self.sock.recvfrom(4096)
            except OSError:
                return
            binding = self.registry.lookup(peer[0])
            if binding is None and not self.registry.allowed(peer[0]):
                continue
            answer = None
            try:
                _txid, name, qtype = parse_query(packet)
                answer = nxdomain(packet)
            except (ValueError, IndexError, struct.error):
                name, qtype = "<malformed>", 0
            run = binding.run if binding else UNREGISTERED_RUN
            source, extra = self.source, {}
            if binding and self.window and not self.window(run):
                source, extra = ev.SOURCE_CELL_GUARD, {"outside_test_window": True}
            # The entry first, the answer second: a name the cell has been answered is a name the ledger has.
            self.ledger.append(run=run, cell=binding.cell if binding else "", source=source,
                               kind=ev.KIND_DNS_QUERY_BLOCKED, qname=name.lower().rstrip("."),
                               qtype=QTYPES.get(qtype, str(qtype)), peer=peer[0], **extra)
            if answer is not None:
                self.sock.sendto(answer, peer)
            if extra and self.on_outside:
                self.on_outside(run)
