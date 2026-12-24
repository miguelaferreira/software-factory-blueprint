"""The process that makes one fetch hop (Z3 code, stdlib only; record `p11-a-fetcher-of-one-hop-under-one-timer`).

    python -I -B worker.py <roots> <job.json> <output folder>

It runs under the fetch sandbox: outbound TCP to one port, no name lookup, no reads of the operator's files, no
writes outside its output folder. The job names one host, one path and one address that Z1 has already vetted. The
worker checks the address again, connects to it and nowhere else, makes one GET, and writes `body` and
`result.json`. It follows no redirect: the status and `Location` go back to Z1 as data.

One timer covers the whole exchange. It is set from a wall-clock time in the job, so the interpreter's start counts
against it. When it fires it shuts the socket down, which ends whatever read is waiting; every phase checks the timer
when it returns, so a forced close is never taken for the end of a body.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import socket
import ssl
import sys
import threading
import time
import zlib

CHUNK = 16 * 1024
EXIT_USAGE = 64
FILE_BODY = "body"
FILE_RESULT = "result.json"
KEPT_HEADERS = ("location", "content-type", "content-encoding")
MAX_KEPT_HEADER_CHARS = 2000
DEFAULT_ACCEPT = "text/html,text/plain;q=0.8"
PHASE_CONNECT = "connect"
PHASE_TLS = "tls"
PHASE_HEAD = "head"  # the status line and the headers
PHASE_BODY = "body"
PHASES = (PHASE_CONNECT, PHASE_TLS, PHASE_HEAD, PHASE_BODY)
DETAIL_ADDRESS = "the address given is not one a fetcher may connect to"
DETAIL_HEADERS = "headers"
DETAIL_ENCODING = "encoding"


class Refused(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code = code
        self.detail = detail


class Deadline:
    """One wall-clock limit for the exchange. `watch` names the socket to shut down when it passes."""

    def __init__(self, at_epoch: float, timeout_code: str):
        self.at = at_epoch
        self.code = timeout_code
        self.expired = threading.Event()
        self._sock: socket.socket | None = None
        self._lock = threading.Lock()
        self._timer = threading.Timer(max(self.left(), 0.0), self._fire)
        self._timer.daemon = True

    def left(self) -> float:
        return self.at - time.time()

    def start(self) -> None:
        self._timer.start()

    def watch(self, sock: socket.socket) -> None:
        with self._lock:
            self._sock = sock
        if self.expired.is_set():
            self._shut()

    def _shut(self) -> None:
        with self._lock:
            sock = self._sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _fire(self) -> None:
        self.expired.set()
        self._shut()

    def check(self) -> None:
        """Called after every step: a step that ended because the socket was shut is a timeout, whatever it returned."""
        if self.expired.is_set() or self.left() <= 0:
            raise Refused(self.code)

    def cancel(self) -> None:
        self._timer.cancel()


def exchange(job: dict, out: str, ev, address_allowed) -> dict:
    result = {"outcome": "", "detail": "", "status": 0, "headers": {}, "size": 0, "sha256": "",
              "seconds": dict.fromkeys(PHASES, 0.0)}
    deadline = Deadline(float(job["deadline_epoch"]), ev.FETCH_TIMEOUT)
    raw: socket.socket | None = None
    started = time.monotonic()
    mark = started

    def phase_done(name: str) -> None:
        nonlocal mark
        now = time.monotonic()
        result["seconds"][name] = round(now - mark, 3)
        mark = now

    try:
        if not job.get("allow_loopback") and not address_allowed(job["address"]):
            raise Refused(ev.FETCH_ADDRESS_REFUSED, DETAIL_ADDRESS)
        deadline.start()
        deadline.check()
        raw = socket.socket(socket.AF_INET6 if ":" in job["address"] else socket.AF_INET, socket.SOCK_STREAM)
        deadline.watch(raw)
        raw.settimeout(max(deadline.left(), 0.001))  # connect is one system call, so its timeout is a real bound
        raw.connect((job["address"], int(job["port"])))
        deadline.check()
        phase_done(PHASE_CONNECT)
        sock: socket.socket = raw
        if job.get("tls", True):
            raw.settimeout(max(deadline.left(), 0.001))
            sock = ssl.create_default_context().wrap_socket(raw, server_hostname=job["host"])
            deadline.check()
        phase_done(PHASE_TLS)
        sock.settimeout(None)  # from here the timer is the bound: it shuts the socket and the waiting read ends
        request = (f"GET {job['path']} HTTP/1.1\r\nHost: {job['host']}\r\nUser-Agent: {job['client_name']}\r\n"
                   f"Accept: {job['accept']}\r\n" "Accept-Encoding: gzip, identity\r\nConnection: close\r\n\r\n")
        sock.sendall(request.encode("ascii"))
        deadline.check()
        response = http.client.HTTPResponse(sock, method="GET")
        response.begin()
        deadline.check()
        phase_done(PHASE_HEAD)
        headers = {k.lower(): v for k, v in response.getheaders()}
        if sum(len(k) + len(v) for k, v in headers.items()) > int(job["max_header_bytes"]):
            raise Refused(ev.FETCH_TOO_LARGE, DETAIL_HEADERS)
        result["status"] = response.status
        result["headers"] = {k: headers[k][:MAX_KEPT_HEADER_CHARS] for k in KEPT_HEADERS if k in headers}
        body = b""
        if response.status not in job["redirect_statuses"]:
            body = read_body(response, headers, deadline, int(job["max_bytes"]), ev)
        phase_done(PHASE_BODY)
        with open(f"{out}/{FILE_BODY}", "wb") as f:
            f.write(body)
        result.update(outcome=ev.FETCH_FETCHED, size=len(body), sha256=hashlib.sha256(body).hexdigest())
    except Refused as refusal:
        result.update(outcome=refusal.code, detail=refusal.detail)
    except ssl.SSLError:
        result.update(outcome=ev.FETCH_TIMEOUT if deadline.expired.is_set() else ev.FETCH_TLS)
    except (TimeoutError, socket.timeout):
        result.update(outcome=ev.FETCH_TIMEOUT)
    except (OSError, http.client.HTTPException, zlib.error, ValueError) as error:
        result.update(outcome=ev.FETCH_TIMEOUT if deadline.expired.is_set() else ev.FETCH_NETWORK,
                      detail="" if deadline.expired.is_set() else type(error).__name__)
    finally:
        deadline.cancel()
        if raw is not None:
            try:
                raw.close()
            except OSError:
                pass
    result["seconds"]["total"] = round(time.monotonic() - started, 3)
    return result


def read_body(response, headers: dict, deadline: Deadline, max_bytes: int, ev) -> bytes:
    encoding = headers.get("content-encoding", "identity").strip().lower()
    if encoding not in ("", "identity", "gzip"):
        raise Refused(ev.FETCH_CONTENT_TYPE, DETAIL_ENCODING)
    inflate = zlib.decompressobj(16 + zlib.MAX_WBITS) if encoding == "gzip" else None
    out = bytearray()
    while True:
        chunk = response.read1(CHUNK)
        deadline.check()  # before the chunk is believed: an empty read after a forced shutdown is not the end
        if not chunk:
            break
        if inflate is None:
            out += chunk
        else:
            while chunk:
                out += inflate.decompress(chunk, max_bytes + 1 - len(out))
                if len(out) > max_bytes:
                    break
                chunk = inflate.unconsumed_tail
        if len(out) > max_bytes:
            raise Refused(ev.FETCH_TOO_LARGE)
    return bytes(out)


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        return EXIT_USAGE
    roots, job_path, out = argv[1:4]
    sys.path[:0] = [r for r in roots.split(":") if r]
    from transform.quiet import no_kernel_settings
    no_kernel_settings()
    from factory import events as ev
    from p10.fetchpolicy import address_allowed
    with open(job_path, encoding="utf-8") as f:
        job = json.load(f)
    result = exchange(job, out, ev, address_allowed)
    with open(f"{out}/{FILE_RESULT}", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
