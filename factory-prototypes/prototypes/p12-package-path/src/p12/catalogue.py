"""The catalogue: the store of verdicts, by ecosystem, name, version and archive hash (Z1; 0138 point 3).

The mirror writes it; the gate only reads it. An admitted verdict counts while the rules it was made under are the ones
in force and nothing has withdrawn it. Operator approvals, withdrawals and fast-path admissions are kept here too,
because they are inputs of the next verdict.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from factory import events as ev
from p12.rules import EVERY_VERSION, Verdict

SCHEMA = """
create table if not exists verdict (ecosystem text, name text, version text, hash text, status text, codes text,
  rules text, made text, primary key (ecosystem, name, version, hash));
create table if not exists mark (ecosystem text, name text, version text, kind text, detail text, made text,
  primary key (ecosystem, name, version, kind));
"""
MARK_WITHDRAWN, MARK_APPROVED, MARK_FAST_PATH, MARK_MALICIOUS = "withdrawn", "approved", "fast-path", "malicious"
MARKS = (MARK_WITHDRAWN, MARK_APPROVED, MARK_FAST_PATH, MARK_MALICIOUS)


@dataclass(frozen=True)
class Entry:
    """One package of a lock, as its adapter reads it."""
    name: str
    version: str
    hashes: tuple[str, ...]


@dataclass(frozen=True)
class Finding:
    code: str
    name: str
    version: str


class Catalogue:
    def __init__(self, path: Path | str = ":memory:", log: Callable[..., None] = lambda kind, **data: None):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._lock = threading.Lock()
        self._db.executescript(SCHEMA)
        self.log = log

    def _all(self, query: str, *values: str) -> list[tuple]:
        with self._lock:
            return self._db.execute(query, values).fetchall()

    def put(self, ecosystem: str, name: str, verdicts: Iterable[tuple[str, Iterable[str], Verdict]], rules: str, made: str) -> None:
        """Stores (version, archive hashes, verdict) for one name; only what changed is written and logged."""
        before = {(v, h): row for v, h, *row in self._all(
            "select version, hash, status, codes, rules from verdict where ecosystem=? and name=?", ecosystem, name)}
        changed = []
        for version, hashes, verdict in verdicts:
            row = [verdict.status, json.dumps(verdict.codes), rules]
            changed += [(ecosystem, name, version, h, *row, made) for h in hashes if before.get((version, h)) != row]
        if not changed:
            return
        with self._lock:
            self._db.execute("begin")
            self._db.executemany("insert or replace into verdict values (?,?,?,?,?,?,?,?)", changed)
            self._db.execute("commit")
        self.log(ev.KIND_PACKAGE_VERDICT, ecosystem=ecosystem, name=name, rules=rules, changed=len(changed),
                 admitted=sum(row[4] == ev.ADMITTED for row in changed))

    def mark(self, ecosystem: str, name: str, version: str, kind: str, detail: str, made: str) -> None:
        if kind not in MARKS:
            raise ValueError(f"mark is not one of {MARKS}")
        self._all("insert or replace into mark values (?,?,?,?,?,?)", ecosystem, name, version, kind, detail, made)

    def mark_all(self, rows: Iterable[tuple[str, str, str, str, str, str]]) -> int:
        """Many marks at once, as (ecosystem, name, version, kind, detail, made): the feed has hundreds of thousands."""
        with self._lock:
            self._db.execute("begin")
            count = self._db.executemany("insert or replace into mark values (?,?,?,?,?,?)", rows).rowcount
            self._db.execute("commit")
        return max(count, 0)

    def withdraw(self, ecosystem: str, name: str, version: str, reason: str, made: str) -> None:
        """From now on no gate accepts the version, whatever its stored verdict says."""
        self.mark(ecosystem, name, version, MARK_WITHDRAWN, reason, made)
        self.log(ev.KIND_PACKAGE_WITHDRAWN, ecosystem=ecosystem, name=name, version=version, reason=reason)

    def marks(self, ecosystem: str, name: str, kind: str) -> frozenset[str]:
        return frozenset(v for (v,) in self._all("select version from mark where ecosystem=? and name=? and kind=?", ecosystem, name, kind))

    def check(self, ecosystem: str, entries: Iterable[Entry], rules: str) -> list[Finding]:
        """What G0 asks (0145): one finding per entry that has no current admitted verdict for each of its hashes."""
        findings = []
        for entry in entries:
            rows = {h: (s, tuple(json.loads(c))) for h, s, c, r in self._all(
                "select hash, status, codes, rules from verdict where ecosystem=? and name=? and version=?",
                ecosystem, entry.name, entry.version) if r == rules}
            marks = {k: self.marks(ecosystem, entry.name, k) for k in (MARK_MALICIOUS, MARK_WITHDRAWN)}
            hit = {k: bool(v & {entry.version, EVERY_VERSION}) for k, v in marks.items()}
            refused = [codes for status, codes in rows.values() if status != ev.ADMITTED]
            if hit[MARK_MALICIOUS]:
                code = ev.CODE_KNOWN_MALICIOUS
            elif hit[MARK_WITHDRAWN]:
                code = ev.CODE_VERSION_WITHDRAWN
            elif not rows:
                code = ev.REFUSAL_NOT_IN_CATALOG
            elif refused:
                code = refused[0][0]
            elif not entry.hashes or not set(entry.hashes) <= set(rows):
                code = ev.CODE_LOCK_HASH_NOT_ADMITTED
            else:
                continue
            findings.append(Finding(code, entry.name, entry.version))
        return findings

    def state(self, ecosystem: str, entries: Iterable[Entry], rules: str) -> str:
        """A hash over the verdicts and marks these entries rest on, for the evidence record (0145 point 5)."""
        digest = hashlib.sha256(rules.encode())
        for entry in sorted(entries, key=lambda e: (e.name, e.version)):
            for table in ("verdict", "mark"):
                rows = self._all(f"select * from {table} where ecosystem=? and name=? and version in (?, ?)",  # noqa: S608
                                 ecosystem, entry.name, entry.version, EVERY_VERSION)
                digest.update(json.dumps(sorted(r[:-1] for r in rows)).encode())  # without the time it was made
        return digest.hexdigest()
