"""Fetch control (Z1; record `p11-a-fetcher-of-one-hop-under-one-timer`).

Z1 decides what may be asked for and where the connection goes; a sandboxed worker makes the connection. Per hop:
the URL is checked, the name is resolved once and every address vetted, and one worker is started under the fetch
sandbox with that one address. A redirect comes back as a status and a `Location`; following it is a new hop with a
new check, a new lookup and a new process. One deadline covers every hop of a request, and Z1 kills a worker that
outlives it.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import socket
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from adapters.fetch_sandbox.interface import ANY_ADDRESS, LOOPBACK, FetchSandbox, Remote
from adapters.parser_sandbox.interface import STATUS_OK, Limits
from factory import events as ev
from factory.ledger import Ledger
from p10 import fetchpolicy as policy
from p11.fetcher import worker
from p11.state import P10_SRC, ROOT, RUN, SRC

WORKER = Path(worker.__file__).resolve()
INTERPRETER_FLAGS = ("-I", "-B")
IMPORT_ROOTS = (SRC, P10_SRC, ROOT / "shared")
# Exactly the files the worker imports beyond the standard library: itself, the address policy, the event codes.
READABLE = (WORKER, WORKER.parent / "__init__.py", SRC / "p11" / "__init__.py", P10_SRC / "p10" / "__init__.py",
            P10_SRC / "p10" / "fetchpolicy.py", ROOT / "shared" / "factory" / "__init__.py",
            ROOT / "shared" / "factory" / "events.py", ROOT / "shared" / "transform" / "__init__.py",
            ROOT / "shared" / "transform" / "quiet.py")
LISTABLE = (*IMPORT_ROOTS, SRC / "p11", SRC / "p11" / "fetcher", P10_SRC / "p10", ROOT / "shared" / "factory",
            ROOT / "shared" / "transform")
GRACE_SECONDS = 2.0  # how long after the deadline Z1 waits before it kills the worker
HTTPS_PORT = 443
MAX_RESULT_BYTES = 16 * 1024
WORKER_OUTCOMES = frozenset({ev.FETCH_FETCHED, ev.FETCH_ADDRESS_REFUSED, ev.FETCH_TOO_LARGE, ev.FETCH_TIMEOUT,
                             ev.FETCH_CONTENT_TYPE, ev.FETCH_TLS, ev.FETCH_NETWORK})
DETAIL_KILLED = "the worker outlived the deadline and was stopped"
DETAIL_NO_RESULT = "the worker left no result"
DETAIL_BAD_RESULT = "the worker's result has the wrong shape"
DETAIL_BODY_MISMATCH = "the body does not match the worker's result"


@dataclass(frozen=True)
class TestRemote:
    """For tests only: every hop connects to this loopback port, whatever the name resolved to. The settings come
    from the test that builds the control, never from a URL."""
    __test__ = False  # not a test class
    port: int
    tls: bool = False


def resolve(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, HTTPS_PORT, type=socket.SOCK_STREAM)
    return sorted({info[4][0] for info in infos})


def result_ok(result) -> bool:
    """The worker's result has the shape Z1 expects: codes, numbers and three short header strings."""
    if not isinstance(result, dict) or result.get("outcome") not in WORKER_OUTCOMES:
        return False
    if not isinstance(result.get("detail"), str) or len(result["detail"]) > 120:
        return False
    if not all(isinstance(result.get(k), int) and not isinstance(result.get(k), bool) for k in ("status", "size")):
        return False
    headers, seconds = result.get("headers"), result.get("seconds")
    if not isinstance(headers, dict) or not set(headers) <= set(worker.KEPT_HEADERS):
        return False
    if not all(isinstance(v, str) and len(v) <= worker.MAX_KEPT_HEADER_CHARS for v in headers.values()):
        return False
    return (isinstance(seconds, dict) and all(isinstance(v, (int, float)) for v in seconds.values())
            and isinstance(result.get("sha256"), str))


class FetchControl:
    def __init__(self, hosts: frozenset[str], sandbox: FetchSandbox, store: Path, *,
                 resolver: Callable[[str], list[str]] = resolve, deadline_seconds: float = policy.DEADLINE_SECONDS,
                 max_bytes: int = policy.MAX_BODY_BYTES, test_remote: TestRemote | None = None,
                 ledger: Ledger | None = None, accept: str = worker.DEFAULT_ACCEPT):
        self.hosts = hosts
        self.sandbox = sandbox
        self.store = Path(store)
        self.resolver = resolver
        self.deadline_seconds = deadline_seconds
        self.max_bytes = max_bytes
        self.test_remote = test_remote
        self.ledger = ledger
        self.accept = accept  # one per control, set by Z1: some interfaces refuse a request that asks for a page

    # -- one hop ---------------------------------------------------------------------------------------------------

    def hop(self, url: str, deadline_epoch: float) -> dict:
        """One checked, sandboxed GET. Returns the worker's result, or a result Z1 wrote itself for a refusal."""
        started = time.monotonic()
        refusal = {"outcome": "", "detail": "", "status": 0, "headers": {}, "size": 0, "sha256": "", "seconds": {}}
        verdict = policy.check_url(url, self.hosts)
        if not verdict.ok:
            return refusal | {"outcome": verdict.code, "detail": verdict.detail}
        parts = urlsplit(url)
        host = parts.hostname.lower()
        try:
            addresses = self.resolver(host)  # once: the address that is vetted is the address that is used
        except OSError:
            addresses = []
        verdict = policy.vet_addresses(addresses)
        if not verdict.ok:
            return refusal | {"outcome": verdict.code, "detail": verdict.detail}
        remaining = deadline_epoch - time.time()
        if remaining <= 0:
            return refusal | {"outcome": ev.FETCH_TIMEOUT}
        test = self.test_remote
        job = {"host": host, "path": (parts.path or "/") + (f"?{parts.query}" if parts.query else ""),
               "address": "127.0.0.1" if test else addresses[0], "port": test.port if test else HTTPS_PORT,
               "tls": test.tls if test else True, "allow_loopback": bool(test), "deadline_epoch": deadline_epoch,
               "max_bytes": self.max_bytes, "max_header_bytes": policy.MAX_HEADER_BYTES,
               "redirect_statuses": list(policy.REDIRECT_STATUSES), "client_name": policy.CLIENT_NAME, "accept": self.accept}
        work = Path(tempfile.mkdtemp(prefix="p11-fetch-", dir=self.store))
        try:
            out = work / "out"
            out.mkdir()
            job_file = work / "job.json"
            job_file.write_text(json.dumps(job))
            command = [sys.executable, *INTERPRETER_FLAGS, str(WORKER), ":".join(str(r) for r in IMPORT_ROOTS),
                       str(job_file), str(out)]
            connect = Remote(job["port"], LOOPBACK if test else ANY_ADDRESS)
            outcome = self.sandbox.run(command, readable=[*READABLE, job_file], output=out, connect=connect,
                                       limits=Limits(wall_seconds=remaining + GRACE_SECONDS), listable=LISTABLE)
            result = self._read(out, outcome.status, refusal)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        result["seconds"] = dict(result.get("seconds") or {}) | {"z1_wall": round(time.monotonic() - started, 3)}
        if self.ledger is not None:
            self.ledger.append(run=RUN, source=ev.SOURCE_FETCH_CONTROL, kind=ev.KIND_FETCH_HOP,
                               outcome=result["outcome"], status=result["status"], size=result["size"],
                               sha256=result["sha256"], seconds=result["seconds"], sandbox_status=outcome.status)
        return result

    def _read(self, out: Path, sandbox_status: str, refusal: dict) -> dict:
        """The worker's result, believed only as far as Z1 can check it. A fetched body is stored by the hash Z1
        computes itself."""
        if sandbox_status != STATUS_OK:
            killed = sandbox_status not in ("failed",)
            return refusal | {"outcome": ev.FETCH_TIMEOUT if killed else ev.FETCH_NETWORK,
                              "detail": DETAIL_KILLED if killed else DETAIL_NO_RESULT}
        path = out / worker.FILE_RESULT
        try:
            if path.stat().st_size > MAX_RESULT_BYTES:
                raise ValueError
            result = json.loads(path.read_text())
        except (OSError, ValueError):
            return refusal | {"outcome": ev.FETCH_NETWORK, "detail": DETAIL_NO_RESULT}
        if not result_ok(result):
            return refusal | {"outcome": ev.FETCH_NETWORK, "detail": DETAIL_BAD_RESULT}
        if result["outcome"] == ev.FETCH_FETCHED:
            body = out / worker.FILE_BODY
            if not body.is_file() or body.stat().st_size > self.max_bytes:
                return refusal | {"outcome": ev.FETCH_TOO_LARGE, "detail": DETAIL_BODY_MISMATCH}
            data = body.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            if digest != result["sha256"] or len(data) != result["size"]:
                return refusal | {"outcome": ev.FETCH_NETWORK, "detail": DETAIL_BODY_MISMATCH}
            target = self.store / digest
            if result["status"] == 200 and not target.exists():
                target.write_bytes(data)
        return result

    # -- one request: hops under one deadline ----------------------------------------------------------------------

    def fetch(self, url: str) -> dict:
        row = {"url": url, "outcome": "", "detail": "", "final_url": "", "redirects": [], "status": 0,
               "content_type": "", "sha256": "", "size": 0, "hops": []}
        self.store.mkdir(parents=True, exist_ok=True)
        deadline_epoch = time.time() + self.deadline_seconds
        url = url.split("#")[0]
        while True:
            result = self.hop(url, deadline_epoch)
            row["hops"].append({"outcome": result["outcome"], "seconds": result["seconds"]})
            row["status"] = result["status"]
            if result["outcome"] != ev.FETCH_FETCHED:
                row.update(outcome=result["outcome"], detail=result["detail"][:120])
                return row
            if result["status"] in policy.REDIRECT_STATUSES:
                verdict, target = policy.next_hop(url, result["headers"].get("location", ""), len(row["redirects"]),
                                                  self.hosts)
                if not verdict.ok:
                    row.update(outcome=verdict.code, detail=verdict.detail[:120])
                    return row
                row["redirects"].append(target)
                url = target
                continue
            break
        row["final_url"] = url
        # A header is the server's text; only the characters a media type can have are kept.
        row["content_type"] = "".join(c for c in result["headers"].get("content-type", "").lower()
                                      if c in "abcdefghijklmnopqrstuvwxyz0123456789/+.;=- ")[:80]
        if result["status"] != 200:
            row.update(outcome=ev.FETCH_HTTP_STATUS, detail=str(result["status"]))
        elif not policy.content_type_ok(row["content_type"]):
            row.update(outcome=ev.FETCH_CONTENT_TYPE, detail=row["content_type"].split(";")[0][:60])
        else:
            row.update(outcome=ev.FETCH_FETCHED, sha256=result["sha256"], size=result["size"])
        return row
