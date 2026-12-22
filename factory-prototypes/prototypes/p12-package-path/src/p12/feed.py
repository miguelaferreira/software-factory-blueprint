"""The feed's malware reports as marks in a catalogue (Z1; 0139 rule 3).

A mirror that can ask about any listed name must know them before it asks: a reported version's archive is never fetched.
An entry that names neither versions nor a range counts for the whole package.

    python -m p12.feed        # once per snapshot: writes `.factory/p12/reported.jsonl`
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path

from adapters.advisory_feed.interface import MalwareReport
from p12.catalogue import MARK_MALICIOUS, Catalogue
from p12.rules import EVERY_VERSION

Row = tuple[str, str, str, str]  # ecosystem, name, version, report


class NoReports(RuntimeError):
    """The reports were never prepared on this machine; a live mirror must not start without them."""


def rows(reports: Iterable[MalwareReport]) -> Iterator[Row]:
    for report in reports:
        if not report.withdrawn:
            versions = (EVERY_VERSION,) if report.every_version or not report.versions else report.versions
            yield from ((report.ecosystem, report.name, v, report.id) for v in versions)


def prepare(reports: Iterable[MalwareReport], path: Path) -> int:
    found = sorted({r[:3]: r for r in rows(reports)}.values())
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text("".join(json.dumps(r) + "\n" for r in found))
    part.replace(path)
    return len(found)


def load(path: Path, catalogue: Catalogue, made: str) -> int:
    if not path.is_file():
        raise NoReports(f"{path} is missing: run `python -m p12.feed`")
    with path.open() as lines:
        return catalogue.mark_all(((e, n, v, MARK_MALICIOUS, report, made) for e, n, v, report in map(json.loads, lines)))


def main() -> int:
    from adapters.advisory_feed.osv.adapter import OsvFeed
    from p12.service import REPORTED
    from p12.snapshot import EXPORTS
    print(prepare((r for export in EXPORTS.values() for r in OsvFeed().malware(export)), REPORTED), "reported versions or packages")
    return 0


if __name__ == "__main__":
    sys.exit(main())
