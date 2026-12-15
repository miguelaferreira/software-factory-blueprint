"""Shared plumbing for the host-side services (gateway, broker, DNS sink).

The services may have to listen on all interfaces, because the sandbox
network's host address only exists once a cell is attached. Every connection
is therefore checked against the run registry: only peers inside a registered
run network (or loopback, for host-side tests) are served. Everyone else is
dropped and logged, so the model key is never offered to the LAN.
"""

from __future__ import annotations

import ipaddress
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from factory.events import KIND_PEER_REJECTED
from factory.ledger import Ledger

LOOPBACK = ipaddress.ip_network("127.0.0.0/8")
UNREGISTERED_RUN = "unregistered"


@dataclass(frozen=True)
class RunBinding:
    run: str
    cell: str
    network: ipaddress.IPv4Network | ipaddress.IPv6Network


class RunRegistry:
    """Maps peer addresses to the run and cell they belong to."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._bindings: dict[str, RunBinding] = {}

    def register(self, run: str, cell: str, network: str) -> None:
        with self._lock:
            self._bindings[run] = RunBinding(run, cell, ipaddress.ip_network(network, strict=False))

    def unregister(self, run: str) -> None:
        with self._lock:
            self._bindings.pop(run, None)

    def active_runs(self) -> list[str]:
        with self._lock:
            return list(self._bindings)

    def lookup(self, ip: str) -> RunBinding | None:
        address = ipaddress.ip_address(ip.split("%")[0])
        if address.version == 6 and address.ipv4_mapped:
            address = address.ipv4_mapped
        with self._lock:
            # Most recent registration wins when networks overlap (loopback in tests).
            for binding in reversed(list(self._bindings.values())):
                if address in binding.network:
                    return binding
        return None

    def allowed(self, ip: str) -> bool:
        if self.lookup(ip) is not None:
            return True
        address = ipaddress.ip_address(ip.split("%")[0])
        return address.is_loopback


class FactoryHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, *, ledger: Ledger, registry: RunRegistry, source: str):
        self.ledger = ledger
        self.registry = registry
        self.source = source
        super().__init__(address, handler)

    def verify_request(self, request, client_address) -> bool:
        ip = client_address[0]
        if self.registry.allowed(ip):
            return True
        self.ledger.append(run=UNREGISTERED_RUN, source=self.source, kind=KIND_PEER_REJECTED, peer=ip)
        return False


class FactoryHandler(BaseHTTPRequestHandler):
    server: FactoryHTTPServer
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):  # noqa: A002 - stdlib signature
        return  # evidence goes to the ledger, not stderr

    def parse_request(self) -> bool:
        # Resolve the run once, when the request arrives. A response can outlive
        # its run: the monitor may remove the cell, and unregister the run, while
        # a model call is still streaming, and that call must still be charged
        # to the run that made it.
        self._binding = self.server.registry.lookup(self.client_address[0])
        return super().parse_request()

    @property
    def binding(self) -> RunBinding | None:
        if not hasattr(self, "_binding"):
            self._binding = self.server.registry.lookup(self.client_address[0])
        return self._binding

    def record(self, kind: str, **data) -> dict:
        binding = self.binding
        run = binding.run if binding else UNREGISTERED_RUN
        cell = binding.cell if binding else ""
        return self.server.ledger.append(run=run, cell=cell, source=self.server.source, kind=kind, **data)

    def read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def send_bytes(self, status: int, body: bytes, content_type: str = "application/json", headers: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)


def start_in_thread(server) -> threading.Thread:
    thread = threading.Thread(target=server.serve_forever, name=f"{server.source}-server", daemon=True)
    thread.start()
    return thread
