"""Counting rows into tables with intervals, for the measurement records."""

from __future__ import annotations

from p10 import stats

MIN_FOR_INTERVAL = 5
ALL = "all"


def share(rows: list[dict], flag) -> dict:
    """How many rows `flag` holds for, with a Wilson 95% interval when there are enough rows."""
    total = len(rows)
    hits = sum(1 for row in rows if flag(row))
    if total < MIN_FOR_INTERVAL:
        return {"n": total, "k": hits}
    return stats.proportion(hits, total)


def by(rows: list[dict], key: str, flag) -> dict:
    """`share` for all rows and for each value of `key`."""
    out = {ALL: share(rows, flag)}
    for value in sorted({str(row.get(key, "")) for row in rows}):
        out[value] = share([row for row in rows if str(row.get(key, "")) == value], flag)
    return out


def counts(rows: list[dict], key: str) -> dict:
    out: dict[str, int] = {}
    for row in rows:
        value = str(row.get(key, ""))
        out[value] = out.get(value, 0) + 1
    return dict(sorted(out.items()))
