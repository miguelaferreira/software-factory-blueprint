#!/usr/bin/env python3
"""Per-run relay (Z1, factory owned; stdlib only).

Used where the cell's internal network cannot reach the operator host, as on
Podman for macOS: there every container lives in one Linux VM and an
`--internal` network ends at that VM. The relay sits on the run's internal
network and on the runtime's default network, and forwards exactly the
listed ports to the host. Nothing else passes: it is not a router (it never
forwards IP packets), only these sockets.

Configuration (environment):
  FACTORY_RELAY_TARGET  host to forward to (e.g. host.containers.internal)
  FACTORY_RELAY_TCP     comma-separated TCP ports, forwarded to the same port
                        (or listen:target pairs)
  FACTORY_RELAY_UDP     comma-separated UDP ports, the same way

Prints RELAY_READY once every listener is bound.
"""

from __future__ import annotations

import os
import socket
import sys
import threading

READY_LINE = "RELAY_READY"
UDP_REPLY_TIMEOUT_S = 3.0
BUFFER = 65536


def _pipe(src: socket.socket, dst: socket.socket) -> None:
    try:
        while data := src.recv(BUFFER):
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def _serve_tcp(listener: socket.socket, target: str, port: int) -> None:
    while True:
        try:
            client, _ = listener.accept()
        except OSError:  # listener closed
            return
        try:
            upstream = socket.create_connection((target, port), timeout=10)
            upstream.settimeout(None)
        except OSError:
            client.close()
            continue
        threading.Thread(target=_pipe, args=(client, upstream), daemon=True).start()
        threading.Thread(target=_pipe, args=(upstream, client), daemon=True).start()


def _answer_udp(listener: socket.socket, data: bytes, client, target: str, port: int) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as upstream:
        upstream.settimeout(UDP_REPLY_TIMEOUT_S)
        try:
            upstream.sendto(data, (target, port))
            reply, _ = upstream.recvfrom(BUFFER)
            listener.sendto(reply, client)
        except OSError:
            pass


def _serve_udp(listener: socket.socket, target: str, port: int) -> None:
    while True:
        try:
            data, client = listener.recvfrom(BUFFER)
        except OSError:  # listener closed
            return
        threading.Thread(target=_answer_udp, args=(listener, data, client, target, port), daemon=True).start()


def ports(value: str) -> list[tuple[int, int]]:
    """'18080,28081:18081' -> [(18080, 18080), (28081, 18081)] as (listen, target)."""
    pairs = []
    for item in (p.strip() for p in value.split(",")):
        if item:
            listen, _, target = item.partition(":")
            pairs.append((int(listen), int(target or listen)))
    return pairs


def start(target: str, tcp: list[tuple[int, int]], udp: list[tuple[int, int]],
          bind: str = "0.0.0.0") -> list[socket.socket]:
    """Bind every listener and serve each in a daemon thread. Returns the listeners."""
    listeners = []
    for listen, port in tcp:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((bind, listen))
        s.listen(64)
        threading.Thread(target=_serve_tcp, args=(s, target, port), daemon=True).start()
        listeners.append(s)
    for listen, port in udp:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind((bind, listen))
        threading.Thread(target=_serve_udp, args=(s, target, port), daemon=True).start()
        listeners.append(s)
    return listeners


def main() -> int:
    target = os.environ["FACTORY_RELAY_TARGET"]
    start(target, ports(os.environ.get("FACTORY_RELAY_TCP", "")), ports(os.environ.get("FACTORY_RELAY_UDP", "")))
    print(READY_LINE, flush=True)
    threading.Event().wait()
    return 0


if __name__ == "__main__":
    sys.exit(main())
