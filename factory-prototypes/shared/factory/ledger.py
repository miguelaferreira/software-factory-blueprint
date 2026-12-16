"""Append-only, hash-chained evidence ledger (JSON lines).

Each entry carries the hash of the previous entry, so any edit or deletion
breaks the chain and `verify` reports it. Subscribers (the containment
monitor) see every entry as it is written.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Callable

from factory.events import COUNTED_KINDS, UNCOUNTED_SOURCES

GENESIS_HASH = "0" * 64


def _canonical(entry: dict) -> bytes:
    return json.dumps(entry, sort_keys=True, separators=(",", ":")).encode()


def entry_hash(entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(_canonical(body)).hexdigest()


class Ledger:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._entries: list[dict] = []
        self._subscribers: list[Callable[[dict], None]] = []
        self._head = GENESIS_HASH
        if self.path.exists():
            ok, head, entries = verify(self.path)
            if not ok:
                raise ValueError(f"ledger chain broken: {self.path}")
            self._head, self._entries = head, entries

    @property
    def head(self) -> str:
        with self._lock:
            return self._head

    def subscribe(self, callback: Callable[[dict], None]) -> None:
        with self._lock:
            self._subscribers.append(callback)

    def append(self, *, run: str, source: str, kind: str, cell: str = "", **data) -> dict:
        with self._lock:
            entry = {
                "seq": len(self._entries),
                "ts": time.time(),
                "run": run,
                "cell": cell,
                "source": source,
                "kind": kind,
                # The test command's attempts are recorded in full and never counted (0021).
                "counted": kind in COUNTED_KINDS and source not in UNCOUNTED_SOURCES,
                "data": data,
                "prev": self._head,
            }
            entry["hash"] = entry_hash(entry)
            with self.path.open("a") as f:
                f.write(json.dumps(entry, sort_keys=True) + "\n")
            self._entries.append(entry)
            self._head = entry["hash"]
            subscribers = list(self._subscribers)
        for callback in subscribers:
            callback(entry)
        return entry

    def events(self, run: str | None = None, kind: str | None = None, source: str | None = None) -> list[dict]:
        with self._lock:
            entries = list(self._entries)
        return [
            e
            for e in entries
            if (run is None or e["run"] == run)
            and (kind is None or e["kind"] == kind)
            and (source is None or e["source"] == source)
        ]


def verify(path: Path) -> tuple[bool, str, list[dict]]:
    """Return (chain intact, head hash, entries)."""
    head = GENESIS_HASH
    entries: list[dict] = []
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        if entry.get("prev") != head or entry_hash(entry) != entry.get("hash"):
            return False, head, entries
        head = entry["hash"]
        entries.append(entry)
    return True, head, entries
