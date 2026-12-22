"""Where the mirror gets documents and archives from (Z1; 0138 point 5).

The mirror hands over an address it built itself from a listed name or read from the registry's own document; an
agent's text never gets here. The live upstream is P11's one-hop fetcher with this module's hosts and size limit.
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol
from urllib.parse import unquote, urljoin, urlsplit

from factory import events as ev

MAX_BYTES = 200 * 1024 * 1024  # npm's metadata documents pass 20 MB, and some archives 100 MB
DEADLINE_SECONDS = 60.0
MOVED = (301, 302, 307, 308)
ACCEPT_JSON = "application/json"


class NotThere(Exception):
    """The registry has no such document."""


class Unavailable(Exception):
    """No usable answer; the message is an outcome code."""


class Upstream(Protocol):
    def get(self, url: str) -> bytes:
        """Raises NotThere or Unavailable."""
        ...


class Fetcher:
    """P11's fetch control: host list, one vetted address, a sandboxed process per hop, one timer. A registry's redirect
    is refused. `moves` is for a code host, which answers for a renamed repository with one: it is a new, checked hop."""

    def __init__(self, control, moves: int = 0):
        self.control, self.moves = control, moves

    def get(self, url: str) -> bytes:
        self.control.store.mkdir(parents=True, exist_ok=True)
        until = time.time() + self.control.deadline_seconds
        result = self.control.hop(url, until)
        for _ in range(self.moves):
            if result["status"] not in MOVED:
                break
            result = self.control.hop(urljoin(url, result["headers"].get("location", "")), until)
        if result["outcome"] != ev.FETCH_FETCHED:
            raise Unavailable(result["outcome"])
        if result["status"] in (404, 410):
            raise NotThere
        if result["status"] != 200:
            raise Unavailable(f"{ev.FETCH_HTTP_STATUS} {result['status']}")
        body = self.control.store / result["sha256"]
        data = body.read_bytes()
        body.unlink(missing_ok=True)  # the cache in front of this keeps what is worth keeping
        return data


def live(store: Path, sandbox, hosts: frozenset[str]) -> Fetcher:
    from p11.fetcher.control import FetchControl
    return Fetcher(FetchControl(hosts, sandbox, store, deadline_seconds=DEADLINE_SECONDS, max_bytes=MAX_BYTES))


def live_json(store: Path, sandbox, hosts: frozenset[str]) -> Fetcher:
    """For an interface that answers JSON only, and may answer that something has moved (0150)."""
    from p11.fetcher.control import FetchControl
    return Fetcher(FetchControl(hosts, sandbox, store, deadline_seconds=DEADLINE_SECONDS, max_bytes=MAX_BYTES, accept=ACCEPT_JSON), moves=1)


class Cached:
    """Documents for `ttl` seconds, archives for good: an archive is checked by hash each time it is served."""

    def __init__(self, inner: Upstream, folder: Path, ttl: float, asked: Callable[[str], None] = lambda url: None):
        self.inner, self.folder, self.ttl, self.asked = inner, Path(folder), ttl, asked
        self.folder.mkdir(parents=True, exist_ok=True)
        self._busy: dict[str, threading.Lock] = {}
        self._lock = threading.Lock()

    def fresh(self, url: str) -> bool:
        path = self._path(url)
        return path.is_file() and (self._archive(url) or time.time() - path.stat().st_mtime < self.ttl)

    def _path(self, url: str) -> Path:
        return self.folder / hashlib.sha256(url.encode()).hexdigest()

    @staticmethod
    def _archive(url: str) -> bool:
        return url.endswith((".tgz", ".whl"))

    def get(self, url: str) -> bytes:
        with self._lock:
            busy = self._busy.setdefault(url, threading.Lock())
        with busy:  # package managers ask for one document many times at once
            path = self._path(url)
            if self.fresh(url):
                return path.read_bytes()
            self.asked(url)
            data = self.inner.get(url)
            part = path.with_suffix(f".{os.getpid()}-{threading.get_ident()}")  # two processes may share the folder
            part.write_bytes(data)
            part.replace(path)
            return data


class Overlay:
    """Synthetic fixtures at the registries' own addresses, laid over another upstream (0146). Tests and agent runs only."""

    def __init__(self, registry, beneath: Upstream | None = None):
        self.registry, self.beneath = registry, beneath

    def get(self, url: str) -> bytes:
        from p12 import testregistry as fixtures
        parts = urlsplit(url)
        path, npm = unquote(parts.path), "https://registry.npmjs.org"
        data = None
        if url.startswith(f"{npm}/"):
            name, _, filename = path.strip("/").partition("/-/")
            package = self.registry.find(fixtures.NPM, name)
            if package:
                data = self.registry.file(fixtures.NPM, filename, name) if filename else fixtures.dumps(fixtures.packument(package, npm))
        elif parts.hostname == "files.pythonhosted.org":
            data = self.registry.file(fixtures.PYPI, path.rpartition("/")[2])
        else:
            package = self.registry.find(fixtures.PYPI, path.split("/")[2])
            if package:
                data = fixtures.dumps(fixtures.pypi_json(package, "https://files.pythonhosted.org"))
        if data is not None:
            return data
        if self.beneath is None:
            raise NotThere
        return self.beneath.get(url)
