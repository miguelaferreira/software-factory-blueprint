"""M3: how many reported npm packages were still unreported when a cooldown of N days would have ended (0137).

Reads the feed and the publish times `p12.backtest` collected. No model, no request, no archive.
"""

from __future__ import annotations

import statistics
import sys
from collections import Counter, defaultdict

from common import NPM, SNAPSHOT, finish, share, spread

from adapters.advisory_feed.osv.adapter import OsvFeed
from p12 import backtest
from p12.rules import instant
from p12.snapshot import EXPORTS, inputs

COOLDOWNS = (0, 1, 3, 7, 14, 30)
EXISTING, NEW = "existing-package", "new-name"
DAY = 86400.0


def days(a: str, b: str) -> float:
    return (instant(b) - instant(a)).total_seconds() / DAY


def classify(report, row: dict) -> tuple[str, str, str] | None:
    """(class, publish time of the first bad version, and of the newest one before the report), or None when no bad version has a publish time. A bad version of
    an existing package came after a version nobody reported; anything else is a name that was bad from its start."""
    times = {v: t for v, t in row["times"].items() if not v.endswith(backtest.PLACEHOLDER_MARK)}
    bad = set(times) if report.every_version or not report.versions else set(times) & set(report.versions)
    if not bad:
        return None
    first = min((times[v] for v in bad), key=instant)
    earlier = [v for v, t in times.items() if v not in bad and instant(t) < instant(first)]
    before = [t for v in bad if instant(t := times[v]) <= instant(report.published)]
    return (EXISTING if earlier else NEW), first, max(before, key=instant, default=first)


def shape(name: str) -> str:
    return name.split("/")[0] if name.startswith("@") else name.replace("_", "-").replace(".", "-").split("-")[0]


def campaigns(rows: list[dict]) -> list[list[dict]]:
    """Groups that aren't independent: one reporter's reports of one day about packages published on one day, or
    packages with one scope or first word reported on one day."""
    parent = list(range(len(rows)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    seen: dict[tuple, int] = {}
    for i, r in enumerate(rows):
        for key in (("batch", r["reported"][:10], r["published"][:10], r["sources"]), ("shape", r["reported"][:10], shape(r["name"]))):
            parent[root(i)] = root(seen.setdefault(key, i))
    groups = defaultdict(list)
    for i, r in enumerate(rows):
        groups[root(i)].append(r)
    return list(groups.values())


def table(values: list[float]) -> dict:
    return {str(c): share(sum(v > c for v in values), len(values)) for c in COOLDOWNS}


def main() -> int:
    reports = [r for r in OsvFeed().malware(EXPORTS[NPM], backtest.YEAR) if not r.withdrawn]
    have = backtest.rows(SNAPSHOT / backtest.FILE_TIMES)
    skipped, rows, seen = Counter(), [], set()
    for report in sorted(reports, key=lambda r: r.published):
        row = have.get(report.name)
        if row is None:
            skipped["not-read-yet"] += 1
        elif row["outcome"] != backtest.READ:
            skipped[row["outcome"]] += 1
        elif (found := classify(report, row)) is None:
            skipped["no-publish-time"] += 1
        elif (report.name, found[1]) in seen:
            skipped["reported-twice"] += 1
        elif (delay := days(found[1], report.published)) < 0:
            skipped["reported-before-this-version"] += 1  # the name was registered again after the report
        else:
            seen.add((report.name, found[1]))
            rows.append({"name": report.name, "kind": found[0], "delay": delay, "from_newest": days(found[2], report.published), "published": found[1], "reported": report.published,
                         "sources": report.sources, "placeholder": row["placeholder"]})
    result = {"reports": len(reports), "with_a_publish_time": len(rows), "left_out": dict(skipped)}
    for kind in (EXISTING, NEW):
        mine = [r for r in rows if r["kind"] == kind]
        groups = campaigns(mine)
        result[kind] = {"delay_days": spread([r["delay"] for r in mine]), "still_unreported_after_days": table([r["delay"] for r in mine]),
                        "lower_bound_counting_from_the_newest_bad_version": table([r["from_newest"] for r in mine]),
                        "campaigns": len(groups), "largest_campaigns": sorted((len(g) for g in groups), reverse=True)[:5],
                        "one_vote_per_campaign": table([statistics.median(r["delay"] for r in g) for g in groups])}
    result[NEW]["by_what_is_left"] = {label: table([r["delay"] for r in rows if r["kind"] == NEW and r["placeholder"] == flag])
                                      for label, flag in (("replaced-by-a-placeholder", True), ("still-listed-or-emptied", False))}
    result["bounds"] = ("the delay counts from the first version the report calls bad. A report that covers every version of an old package may be "
                        "about its last one only; the lower bound counts from the newest reported version before the report")
    result["biases"] = ["a report is dated after detection, so these shares are too high", "versions without a publish time are left out and are not a random part",
                        "mass reports are not independent; one vote per campaign shows by how much"]
    result["pypi"] = "not measurable: the index keeps no publish time for a removed project"
    return finish("m3-cooldown-backtest", result, inputs=inputs(EXPORTS[NPM], SNAPSHOT / backtest.FILE_TIMES))


if __name__ == "__main__":
    sys.exit(main())
