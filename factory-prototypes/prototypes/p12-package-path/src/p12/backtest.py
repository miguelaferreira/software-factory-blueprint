"""M3's input: when the reported versions were published (0137 point 2). Metadata only, by construction.

`PublishTimes.of(name)` is the only thing here that causes a request. It takes a name, builds the address of that name's
metadata document itself, and refuses any address that isn't of that form. There is no parameter for an address, a
version or a file. A reported package's archive is never asked for.

    python -m p12.backtest collect --minutes 10      # resumes where it stopped
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from adapters.advisory_feed.osv.adapter import OsvFeed
from adapters.registry.interface import Unreadable
from adapters.registry.npm.adapter import NpmRegistry
from p12.upstream import NotThere, Unavailable

YEAR = "2026"
METADATA_ADDRESS = re.compile(r"https://registry\.npmjs\.org/[^/?#]+")  # one path segment; an archive's address has three
PLACEHOLDER_MARK = "-security"  # npm puts a version like 0.0.1-security in the place of a package it removed
READ, NOT_THERE, NO_ANSWER, NOT_A_NAME = "read", "not-there", "no-answer", "not-a-name"
WORKERS = 8
FILE_TIMES = "npm-2026-times.jsonl"


class ArchiveRefused(ValueError):
    """An address that isn't a metadata document's. Reaching this is a bug; nothing was requested."""


class PublishTimes:
    def __init__(self, get: Callable[[str], bytes]):
        self._get = get
        self._form = NpmRegistry()

    def of(self, name: str) -> dict:
        """{"name", "outcome", "times", "listed", "placeholder"}: publish times of every version the registry remembers,
        and which of them it still lists."""
        row = {"name": name, "outcome": NOT_A_NAME, "times": {}, "listed": [], "placeholder": False}
        if not self._form.name_ok(name):
            return row
        url = self._form.metadata_url(name)
        if not METADATA_ADDRESS.fullmatch(url):
            raise ArchiveRefused(name)
        try:
            facts = self._form.dates(name, self._get(url))
        except NotThere:
            return row | {"outcome": NOT_THERE}
        except (Unavailable, Unreadable):
            return row | {"outcome": NO_ANSWER}
        times, listed = facts
        return row | {"outcome": READ, "times": times, "listed": listed,
                      "placeholder": bool(listed) and all(v.endswith(PLACEHOLDER_MARK) for v in listed)}


def reported_names(export: Path) -> list[str]:
    return sorted({r.name for r in OsvFeed().malware(export, YEAR) if not r.withdrawn})


def rows(path: Path) -> dict[str, dict]:
    found = {}
    if path.is_file():
        for line in path.read_text().splitlines():
            row = json.loads(line)
            found[row["name"]] = row
    return found


def collect(names: list[str], times: PublishTimes, path: Path, seconds: float, workers: int = WORKERS) -> dict[str, int]:
    """Reads what is missing, in random order, so that a run that was stopped early is a random sample."""
    have = {n for n, r in rows(path).items() if r["outcome"] != NO_ANSWER}
    left = [n for n in names if n not in have]
    random.Random(YEAR).shuffle(left)
    end, lock, done = time.monotonic() + seconds, threading.Lock(), 0
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as out, ThreadPoolExecutor(workers) as pool:
        def one(name: str) -> None:
            nonlocal done
            if time.monotonic() < end:
                row = times.of(name)
                with lock:
                    out.write(json.dumps(row) + "\n")
                    out.flush()
                    done += 1
        list(pool.map(one, left))
    return {"names": len(names), "read_before": len(names) - len(left), "read_now": done, "left": len(left) - done}


def main(argv: list[str]) -> int:
    from adapters.fetch_sandbox.macos_sandbox_exec.adapter import MacosFetchSandbox
    from p12.service import STATE
    from p12.snapshot import SNAPSHOT
    from p12.upstream import live
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("step", choices=["collect"])
    parser.add_argument("--minutes", type=float, default=10)
    args = parser.parse_args(argv)
    get = live(STATE / "fetch-m3", MacosFetchSandbox(), NpmRegistry.hosts).get
    print(json.dumps(collect(reported_names(SNAPSHOT / "osv-npm" / "all.zip"), PublishTimes(get), SNAPSHOT / FILE_TIMES, args.minutes * 60)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
