"""Advisory feed contract (capability: which versions are vulnerable, fixed or reported as malicious; 0137, 0141).

An adapter reads a feed's bulk export from disk. It opens no connection and never names an archive. Summaries, details
and links are remote text and stay in the feed.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class Span:
    """Affected from `introduced` (inclusive; "0" is the first version) to `fixed` (exclusive) or `last` (inclusive)."""
    introduced: str
    fixed: str = ""
    last: str = ""


@dataclass(frozen=True)
class Advisory:
    id: str
    ecosystem: str
    name: str
    published: str  # ISO 8601, UTC
    spans: tuple[Span, ...]
    versions: tuple[str, ...] = ()  # versions the entry lists one by one

    @property
    def fixes(self) -> tuple[str, ...]:
        return tuple(s.fixed for s in self.spans if s.fixed)


@dataclass(frozen=True)
class MalwareReport:
    id: str
    ecosystem: str
    name: str
    published: str
    versions: tuple[str, ...]  # empty when the entry covers every version
    every_version: bool
    sources: tuple[str, ...]  # who reported it, as short ids
    withdrawn: bool = False


class AdvisoryFeed(Protocol):
    def advisories(self, export: Path, names: frozenset[str] | None = None) -> Iterator[Advisory]:
        """Entries that aren't malware reports, for these names or for all. One per affected package."""
        ...

    def malware(self, export: Path, since: str = "") -> Iterator[MalwareReport]:
        """Malware reports published at or after `since`. One per affected package."""
        ...
