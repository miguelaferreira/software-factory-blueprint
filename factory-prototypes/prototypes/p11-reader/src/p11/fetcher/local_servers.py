"""Local servers with real sockets for the fetcher's tests and for M9 (record
`p11-a-fetcher-of-one-hop-under-one-timer`, point 6). Each accepts on loopback and misbehaves in one way. Nothing
here is used by a real fetch."""

from __future__ import annotations

import socket
import threading
import time

STATUS_LINE = b"HTTP/1.1 200 OK\r\n"
HEADERS_HTML = b"Content-Type: text/html; charset=utf-8\r\nConnection: close\r\n"
END_OF_HEADERS = b"\r\n"
BODY = b"<html><body><p>a small page</p></body></html>"
DRIP_SECONDS = 0.25
DRIP_BYTES = 400  # more bytes than any deadline in the tests leaves time for


class Server:
    """Accepts connections and hands each to `serve` on its own thread, until closed."""

    def __init__(self, serve):
        self.serve = serve
        self.requests = 0
        self._listener = socket.socket()
        self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen(16)
        self.port = self._listener.getsockname()[1]
        self._closed = threading.Event()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while not self._closed.is_set():
            try:
                conn, _ = self._listener.accept()
            except OSError:
                return
            self.requests += 1
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn: socket.socket):
        try:
            self.serve(conn, self._closed)
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def close(self):
        self._closed.set()
        self._listener.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def read_request(conn: socket.socket) -> bytes:
    conn.settimeout(5)
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = conn.recv(4096)
        if not chunk:
            break
        data += chunk
    return data


def drip(conn: socket.socket, data: bytes, closed: threading.Event) -> None:
    for index in range(len(data)):
        if closed.is_set():
            return
        conn.sendall(data[index:index + 1])
        time.sleep(DRIP_SECONDS)


def plain(body: bytes = BODY, headers: bytes = HEADERS_HTML):
    def serve(conn, closed):
        read_request(conn)
        conn.sendall(STATUS_LINE + headers + b"Content-Length: " + str(len(body)).encode() + b"\r\n"
                     + END_OF_HEADERS + body)
    return serve


def drip_status_line(conn, closed):
    read_request(conn)
    drip(conn, (b"HTTP/1.1 200 " + b"O" * DRIP_BYTES), closed)


def drip_headers(conn, closed):
    read_request(conn)
    conn.sendall(STATUS_LINE)
    drip(conn, b"X-Slow: " + b"a" * DRIP_BYTES, closed)


def drip_body(conn, closed):
    read_request(conn)
    conn.sendall(STATUS_LINE + HEADERS_HTML + END_OF_HEADERS)
    drip(conn, b"b" * DRIP_BYTES, closed)


def silent(conn, closed):
    """Accepts and never sends a byte: a TLS client waits here for the server's hello."""
    closed.wait(30)


def oversized(size: int):
    def serve(conn, closed):
        read_request(conn)
        conn.sendall(STATUS_LINE + HEADERS_HTML + END_OF_HEADERS)
        block = b"x" * 65536
        sent = 0
        while sent < size and not closed.is_set():
            conn.sendall(block)
            sent += len(block)
    return serve


def redirect(location: str):
    def serve(conn, closed):
        read_request(conn)
        conn.sendall(b"HTTP/1.1 302 Found\r\nLocation: " + location.encode() + b"\r\nContent-Length: 0\r\n"
                     b"Connection: close\r\n\r\n")
    return serve
