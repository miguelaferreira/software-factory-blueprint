"""OSV's bulk export: one zip per ecosystem, one JSON file per entry (0137, 0141)."""

from __future__ import annotations

import json
import re
import zipfile
from collections.abc import Iterator
from pathlib import Path

from adapters.advisory_feed.interface import Advisory, MalwareReport, Span

MALWARE = "MAL-"
ECOSYSTEMS = {"npm": "npm", "PyPI": "pypi"}
RANGE_TYPES = ("SEMVER", "ECOSYSTEM")
ORIGINS = "malicious-packages-origins"
SOURCE = re.compile(r"[A-Za-z0-9._-]{1,60}")
SEPARATORS = re.compile(r"[-_.]+")


def _rows(value: object) -> list[dict]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _spans(affected: dict) -> tuple[Span, ...]:
    found = []
    for row in _rows(affected.get("ranges")):
        if row.get("type") not in RANGE_TYPES:
            continue
        start = ""
        for event in _rows(row.get("events")):
            if isinstance(event.get("introduced"), str):
                if start:
                    found.append(Span(start))
                start = event["introduced"]
            elif start and isinstance(event.get("fixed"), str):
                found.append(Span(start, fixed=event["fixed"]))
                start = ""
            elif start and isinstance(event.get("last_affected"), str):
                found.append(Span(start, last=event["last_affected"]))
                start = ""
        if start:
            found.append(Span(start))
    return tuple(found)


class OsvFeed:
    @staticmethod
    def _entries(export: Path, malware: bool) -> Iterator[dict]:
        with zipfile.ZipFile(export) as archive:
            for name in archive.namelist():
                if name.startswith(MALWARE) == malware and name.endswith(".json"):
                    entry = json.loads(archive.read(name))
                    if isinstance(entry, dict):
                        yield entry

    @staticmethod
    def _affected(entry: dict) -> Iterator[tuple[str, str, dict]]:
        for affected in _rows(entry.get("affected")):
            package = affected.get("package")
            if isinstance(package, dict) and package.get("ecosystem") in ECOSYSTEMS and isinstance(package.get("name"), str):
                ecosystem, name = ECOSYSTEMS[package["ecosystem"]], package["name"]
                yield ecosystem, SEPARATORS.sub("-", name).lower() if ecosystem == "pypi" else name, affected

    def advisories(self, export: Path, names: frozenset[str] | None = None) -> Iterator[Advisory]:
        for entry in self._entries(export, malware=False):
            if entry.get("withdrawn"):
                continue
            for ecosystem, name, affected in self._affected(entry):
                if names is None or name in names:
                    versions = affected.get("versions")
                    listed = tuple(v for v in versions if isinstance(v, str)) if isinstance(versions, list) else ()
                    yield Advisory(str(entry.get("id", "")), ecosystem, name, str(entry.get("published", "")), _spans(affected), listed)

    def malware(self, export: Path, since: str = "") -> Iterator[MalwareReport]:
        for entry in self._entries(export, malware=True):
            if str(entry.get("published", "")) < since:
                continue
            extra = entry.get("database_specific")
            origins = _rows(extra.get(ORIGINS)) if isinstance(extra, dict) else []
            sources = tuple(sorted({o["source"] for o in origins if isinstance(o.get("source"), str) and SOURCE.fullmatch(o["source"])}))
            for ecosystem, name, affected in self._affected(entry):
                versions = affected.get("versions")
                listed = tuple(v for v in versions if isinstance(v, str)) if isinstance(versions, list) else ()
                open_ended = any(s.introduced == "0" and not s.fixed and not s.last for s in _spans(affected))
                yield MalwareReport(str(entry.get("id", "")), ecosystem, name, str(entry.get("published", "")), listed,
                                    open_ended, sources, bool(entry.get("withdrawn")))
