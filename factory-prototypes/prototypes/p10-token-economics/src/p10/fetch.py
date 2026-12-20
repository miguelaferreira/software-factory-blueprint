"""The P10 fetcher (pipeline stage 3, as a host process; record `p10-host-fetcher-with-address-checks`).

    python -m p10.fetch            # dry run: says what would be fetched, resolves nothing
    python -m p10.fetch --go       # fetch every approved URL that has no manifest row yet

It takes catalogue URLs only, resolves each name once, refuses any address that is not global, connects to the vetted
address itself, follows at most 5 redirects inside the catalogue, caps size and time, runs no JavaScript, and stores
the bytes by hash outside git. It does nothing with a body except hash it and store it.
"""

from __future__ import annotations

import hashlib
import http.client
import socket
import ssl
import sys
import time
import urllib.robotparser
import zlib
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from factory import events as ev
from factory.ledger import Ledger
from factory.manifest import OperatorKey
from p10 import catalogue, corpus
from p10 import fetchpolicy as policy
from p10.state import factory_state, p10_state, refuse_provider_key

CHUNK = 16 * 1024  # the most one `read1` returns; it returns sooner with whatever has arrived
ROBOTS_MAX_BYTES = 512 * 1024
RUN = "p10"


class FetchRefused(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code} {detail}".strip())
        self.code = code
        self.detail = detail


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    """TLS to `host`, over a socket opened to the address that was vetted, not to whatever the name says now."""

    def __init__(self, host: str, address: str, timeout: float, context: ssl.SSLContext):
        super().__init__(host, 443, timeout=timeout, context=context)
        self._address = address
        self._tls = context

    def connect(self):
        sock = socket.create_connection((self._address, 443), self.timeout)
        self.sock = self._tls.wrap_socket(sock, server_hostname=self.host)


def resolve(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return sorted({info[4][0] for info in infos})


def open_connection(host: str, address: str, timeout: float) -> http.client.HTTPConnection:
    return PinnedHTTPSConnection(host, address, timeout, ssl.create_default_context())


class Fetcher:
    def __init__(self, catalogue_hosts: frozenset[str], *, resolver: Callable[[str], list[str]] = resolve,
                 connector: Callable[[str, str, float], http.client.HTTPConnection] = open_connection,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
                 honour_robots: bool = True):
        self.hosts = catalogue_hosts
        self.resolver = resolver
        self.connector = connector
        self.clock = clock
        self.sleep = sleep
        self.honour_robots = honour_robots
        self._last_request: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    # -- one request, no redirects ---------------------------------------------------------------------------

    def _get(self, url: str, deadline: float, max_bytes: int) -> tuple[int, dict, bytes]:
        verdict = policy.check_url(url, self.hosts)
        if not verdict.ok:
            raise FetchRefused(verdict.code, verdict.detail)
        parts = urlsplit(url)
        host = parts.hostname.lower()
        try:
            addresses = self.resolver(host)
        except OSError:
            addresses = []
        verdict = policy.vet_addresses(addresses)
        if not verdict.ok:
            raise FetchRefused(verdict.code, verdict.detail)
        wait = self._last_request.get(host, -1e9) + policy.HOST_INTERVAL_SECONDS - self.clock()
        if wait > 0:
            self.sleep(wait)
        self._last_request[host] = self.clock()
        remaining = deadline - self.clock()
        if remaining <= 0:
            raise FetchRefused(ev.FETCH_TIMEOUT)
        conn = self.connector(host, addresses[0], remaining)
        try:
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            conn.request("GET", path, headers={"Host": host, "User-Agent": policy.CLIENT_NAME,
                                                "Accept": "text/html,text/plain;q=0.8",
                                                "Accept-Encoding": "gzip, identity", "Connection": "close"})
            # Taken now: once the headers of a closing response are read, `http.client` drops its own reference
            # and the response reads on from this socket (record `p10-a-read-that-returns-when-bytes-arrive`).
            sock = getattr(conn, "sock", None)
            if sock is None:
                raise FetchRefused(ev.FETCH_NETWORK, "no socket to time")
            response = conn.getresponse()
            headers = {k.lower(): v for k, v in response.getheaders()}
            if sum(len(k) + len(v) for k, v in headers.items()) > policy.MAX_HEADER_BYTES:
                raise FetchRefused(ev.FETCH_TOO_LARGE, "headers")
            body = b"" if response.status in policy.REDIRECT_STATUSES else self._body(sock, response, headers,
                                                                                    deadline, max_bytes)
            return response.status, headers, body
        except ssl.SSLError as exc:
            raise FetchRefused(ev.FETCH_TLS, type(exc).__name__) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise FetchRefused(ev.FETCH_TIMEOUT) from exc
        except (OSError, http.client.HTTPException, zlib.error) as exc:
            raise FetchRefused(ev.FETCH_NETWORK, type(exc).__name__) from exc
        finally:
            conn.close()

    def _body(self, sock, response, headers: dict, deadline: float, max_bytes: int) -> bytes:
        encoding = headers.get("content-encoding", "identity").strip().lower()
        if encoding not in ("", "identity", "gzip"):
            raise FetchRefused(ev.FETCH_CONTENT_TYPE, f"encoding {encoding[:20]}")
        inflate = zlib.decompressobj(16 + zlib.MAX_WBITS) if encoding == "gzip" else None
        out = bytearray()
        while True:
            # The deadline is a wall-clock limit for the body: no read may wait longer than what is left of it,
            # however the server paces its bytes (record `p10-fetch-deadline-and-conditions`). `read1` reads the
            # socket at most once; `read(n)` would go on reading until it had `n` bytes, with a fresh timeout each
            # time. The status line and headers are not bounded this way: a known gap, named in the later record.
            remaining = deadline - self.clock()
            if remaining <= 0:
                raise FetchRefused(ev.FETCH_TIMEOUT)
            sock.settimeout(remaining)
            chunk = response.read1(CHUNK)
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
                raise FetchRefused(ev.FETCH_TOO_LARGE, f"over {max_bytes} bytes")
        return bytes(out)

    # -- robots ----------------------------------------------------------------------------------------------

    def _allowed_by_robots(self, url: str, deadline: float) -> bool:
        if not self.honour_robots:
            return True
        host = urlsplit(url).hostname.lower()
        if host not in self._robots:
            parser = None
            try:
                status, _, body = self._get(f"https://{host}/robots.txt", deadline, ROBOTS_MAX_BYTES)
                if status == 200:
                    parser = urllib.robotparser.RobotFileParser()
                    parser.parse(body.decode("utf-8", "replace").splitlines())
            except FetchRefused:
                parser = None  # no readable robots.txt: nothing is disallowed
            self._robots[host] = parser
        parser = self._robots[host]
        return parser is None or parser.can_fetch(policy.CLIENT_NAME, url)

    # -- one catalogued URL ------------------------------------------------------------------------------------

    def fetch(self, source: catalogue.Source, store: Path) -> dict:
        row = {"id": source.id, "url": source.url, "class": source.source_class, "subclass": source.subclass,
               "outcome": "", "detail": "", "final_url": "", "redirects": [], "status": 0, "content_type": "",
               "charset": "", "sha256": "", "size": 0,
               "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        deadline = self.clock() + policy.DEADLINE_SECONDS
        url = source.url.split("#")[0]
        try:
            if not self._allowed_by_robots(url, self.clock() + policy.DEADLINE_SECONDS):
                raise FetchRefused(ev.FETCH_ROBOTS)
            while True:
                status, headers, body = self._get(url, deadline, policy.MAX_BODY_BYTES)
                row["status"] = status
                if status in policy.REDIRECT_STATUSES:
                    verdict, target = policy.next_hop(url, headers.get("location", ""), len(row["redirects"]),
                                                      self.hosts)
                    if not verdict.ok:
                        raise FetchRefused(verdict.code, verdict.detail)
                    row["redirects"].append(target)
                    url = target
                    continue
                break
            row["final_url"] = url
            # A header is the server's text; only the characters a media type can have go into the manifest.
            row["content_type"] = "".join(c for c in headers.get("content-type", "").lower()
                                          if c in "abcdefghijklmnopqrstuvwxyz0123456789/+.;=- ")[:80]
            row["charset"] = policy.charset_of(row["content_type"])
            if status != 200:
                raise FetchRefused(ev.FETCH_HTTP_STATUS, str(status))
            if not policy.content_type_ok(row["content_type"]):
                raise FetchRefused(ev.FETCH_CONTENT_TYPE, row["content_type"].split(";")[0][:60])
            digest = hashlib.sha256(body).hexdigest()
            target = Path(store) / digest
            if not target.exists():
                target.write_bytes(body)
            row.update(outcome=ev.FETCH_FETCHED, sha256=digest, size=len(body))
        except FetchRefused as refusal:
            row.update(outcome=refusal.code, detail=refusal.detail[:120])
        return row


def main(argv: list[str]) -> int:
    refuse_provider_key()
    go = "--go" in argv
    sources = catalogue.load()
    manifest = corpus.load_manifest()
    done = {row["id"] for row in manifest["rows"]}
    todo = [s for s in sources if s.id not in done]
    by_class: dict[str, int] = {}
    for s in todo:
        by_class[s.source_class] = by_class.get(s.source_class, 0) + 1
    print(f"{len(sources)} listed, {len(done)} already in the manifest, {len(todo)} to fetch from "
          f"{len({s.host for s in todo})} hosts: {by_class}")
    key = OperatorKey(factory_state() / "keys")
    status = catalogue.approval_status(key.public.read_text()) if key.public.exists() else catalogue.NOT_APPROVED
    print(f"approval: {status}")
    if not go:
        print("dry run: nothing resolved, nothing fetched. Pass --go to fetch.")
        return 0
    if status != catalogue.APPROVED:
        print(f"refused ({ev.FETCH_NOT_APPROVED}): the operator approves the list with scripts/approve_sources.py")
        return 2
    manifest["sources_sha256"] = catalogue.sources_hash()
    ledger = Ledger(p10_state() / "ledgers" / "fetch.jsonl")
    fetcher = Fetcher(catalogue.hosts(sources))
    for index, source in enumerate(todo, 1):
        row = fetcher.fetch(source, corpus.objects_dir())
        manifest["rows"].append(row)
        corpus.save_manifest(manifest)
        ledger.append(run=RUN, source=ev.SOURCE_FETCHER, kind=ev.KIND_FETCH_RESULT, id=row["id"],
                      outcome=row["outcome"], sha256=row["sha256"], size=row["size"], status=row["status"],
                      redirects=len(row["redirects"]))
        print(f"{index:4d}/{len(todo)} {row['outcome']:28s} {row['size']:9d} {source.id}")
    outcomes: dict[str, int] = {}
    for row in manifest["rows"]:
        outcomes[row["outcome"]] = outcomes.get(row["outcome"], 0) + 1
    print(f"manifest: {outcomes}; hash {corpus.manifest_hash()[:16]}; ledger head {ledger.head[:16]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
