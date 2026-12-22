"""The arithmetic of the measurements (0171), over plain rows. Intervals resample tasks, so runs of a task stay together."""

from __future__ import annotations

import math
import random
from collections import defaultdict
from statistics import mean
from typing import Callable, Iterable

RESAMPLES, SEED, LEVEL = 10_000, 171, 0.90
FEWEST_TASKS = 5  # below it: "not measured"
NOT_MEASURED = "not measured"
Rows = list[dict]


def by(rows: Iterable[dict], *names: str) -> dict:
    found: dict = defaultdict(list)
    for row in rows:
        found[row[names[0]] if len(names) == 1 else tuple(row[n] for n in names)].append(row)
    return dict(found)


def quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    at = q * (len(ordered) - 1)
    low = math.floor(at)
    return ordered[low] + (at - low) * (ordered[min(low + 1, len(ordered) - 1)] - ordered[low])


def interval(rows: Rows, value: Callable[[Rows], float], resamples: int = RESAMPLES) -> dict:
    """`value` over the rows, with its interval from resampling tasks. A resample in which it has no value is left out and
    counted: a price per accepted change does not exist where nothing was accepted."""
    groups = [group for _, group in sorted(by(rows, "task").items())]
    if len(groups) < FEWEST_TASKS:
        return {"value": NOT_MEASURED, "tasks": len(groups), "tries": len(rows)}
    draw, found = random.Random(SEED), []
    for _ in range(resamples):
        try:
            # A task drawn twice counts as two tasks: under one name its runs would be pooled, and the interval too narrow.
            found.append(value([row | {"task": n} for n in range(len(groups)) for row in draw.choice(groups)]))
        except (ZeroDivisionError, ValueError):
            pass
    try:
        point: float | str = round(value(rows), 4)
    except (ZeroDivisionError, ValueError):
        point = NOT_MEASURED
    tail = (1 - LEVEL) / 2
    return {"value": point, "low": round(quantile(found, tail), 4) if found else NOT_MEASURED, "high": round(quantile(found, 1 - tail), 4) if found else NOT_MEASURED,
            "tasks": len(groups), "tries": len(rows), "resamples_without_a_value": resamples - len(found)}


def accepted(row: dict) -> bool:
    return row["outcome"] in ("accepted", "merged")


def rate(rows: Rows) -> float:
    return sum(map(accepted, rows)) / len(rows)


def cost_per_accepted(rows: Rows) -> float:
    """All the dollars, those of failures included, over what was accepted."""
    return sum(r["spent_usd"] for r in rows) / sum(map(accepted, rows))


def sigma(rows: Rows) -> float:
    """The spread between runs of one task on one model, on the natural log scale, pooled over tasks."""
    squares, degrees = 0.0, 0
    for group in by(rows, "task", "tier").values():
        logs = [math.log(r["spent_usd"]) for r in group if r["spent_usd"] > 0]
        if len(logs) > 1:
            squares += sum((x - mean(logs)) ** 2 for x in logs)
            degrees += len(logs) - 1
    return math.sqrt(squares / degrees)


def ratio(rows: Rows, over: str, under: str) -> float:
    """The geometric mean over tasks of the price of a try on one tier over the other."""
    logs = []
    for group in by(rows, "task").values():
        costs = {tier: [r["spent_usd"] for r in group if r["tier"] == tier and r["spent_usd"] > 0] for tier in (over, under)}
        if all(costs.values()):
            logs.append(math.log(mean(costs[over])) - math.log(mean(costs[under])))
    return math.exp(mean(logs))


def escalated(rows: Rows, retries: Rows, low: str, high: str) -> dict:
    """Start on `low`, continue a rejected try once on `high`: its price per accepted change, that of starting on `high`, and
    the acceptance on `low` at which the two are equal. Only tasks run on both tiers count."""
    both = {t for t, group in by(rows, "task").items() if {r["tier"] for r in group} >= {low, high}}
    first = [r for r in rows if r["task"] in both and r["tier"] == low]
    strong = [r for r in rows if r["task"] in both and r["tier"] == high]
    second = [r for r in retries if r["tier"] == high]
    cost_low, cost_high, cost_retry = (mean(r["spent_usd"] for r in group) for group in (first, strong, second))
    a_low, a_high, repaired = rate(first), rate(strong), rate(second)
    price = (cost_low + (1 - a_low) * cost_retry) / (a_low + (1 - a_low) * repaired)
    per_high = cost_high / a_high
    even = (cost_low + cost_retry - per_high * repaired) / (cost_retry + per_high * (1 - repaired))
    return {"start_low_usd_per_accepted": price, "start_high_usd_per_accepted": per_high, "acceptance_low": a_low, "acceptance_high": a_high,
            "repair_rate_high": repaired, "break_even_acceptance": even}


def context(row: dict) -> int:
    """The largest context any call of the try carried, in tokens."""
    return max((tokens_in(c["usage"]) for c in row["calls"]), default=0)


def tokens_in(usage: dict) -> int:
    return sum(usage.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))


def tokens(rows: Rows) -> dict[str, float]:
    kinds = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens")
    return {k: round(mean(sum(c["usage"].get(k) or 0 for c in r["calls"]) for r in rows), 1) for k in kinds}


def cache_hit(rows: Rows) -> float:
    calls = [c["usage"] for r in rows for c in r["calls"]]
    return sum(u.get("cache_read_input_tokens") or 0 for u in calls) / sum(map(tokens_in, calls))


def cut_at(row: dict, budget: float) -> float:
    """What the try would have cost under `budget`: calls in order until one passes it."""
    spent = 0.0
    for call in row["calls"]:
        if spent >= budget:
            break
        spent += call["usd"]
    return spent


def replayed_budget(rows: Rows, share: float = 0.80) -> dict:
    """The budget at what `share` of the accepted tries of OTHER tasks of the type and tier needed (0171 point 5)."""
    honest = lost = 0
    saved, spent, budgets = 0.0, 0.0, {}
    for (kind, tier), group in by(rows, "type", "tier").items():
        for task, mine in by(group, "task").items():
            others = [r for r in group if r["task"] != task and accepted(r)]
            if len(by(others, "task")) < FEWEST_TASKS:
                continue
            budget = budgets[f"{kind}/{tier}/{task}"] = round(quantile([r["spent_usd"] for r in others], share), 4)
            for row in mine:
                if accepted(row):
                    honest += 1
                    lost += row["spent_usd"] > budget
                else:
                    spent += row["spent_usd"]
                    saved += row["spent_usd"] - min(row["spent_usd"], cut_at(row, budget))
    return {"share": share, "honest_tries": honest, "honest_cut": lost, "honest_cut_share": round(lost / honest, 4) if honest else NOT_MEASURED,
            "failed_usd": round(spent, 4), "failed_usd_saved": round(saved, 4), "budgets": budgets}


def expected_task(rows: Rows, retry_usd: float | None, low: str) -> float:
    """What a task of this kind is expected to cost when it starts on `low`: one try, and for the share that fails, a second."""
    mine = [r for r in rows if r["tier"] == low]
    cost = mean(r["spent_usd"] for r in mine)
    again = retry_usd if retry_usd is not None else mean([r["spent_usd"] for r in rows if r["tier"] != low] or [2 * cost])
    return cost + (1 - rate(mine)) * again


def forecast(tasks: list[dict], rows: Rows, retry_usd: float | None, low: str) -> dict[str, float]:
    """Dollars per spec before it starts, from tries of OTHER specs: the same type and repository, else the same repository,
    else everything. `tasks`: task, spec, type, repository."""
    found: dict[str, float] = defaultdict(float)
    for task in tasks:
        others = [r for r in rows if r["spec"] != task["spec"]]
        for match in (("type", "repository"), ("repository",), ()):
            near = [r for r in others if all(r[k] == task[k] for k in match)]
            if any(r["tier"] == low for r in near):
                found[task["spec"]] += expected_task(near, retry_usd, low)
                break
    return {k: round(v, 4) for k, v in found.items()}


def pauses(tries: Rows, tasks: list[dict], forecasts: dict[str, float], factor: float) -> list[dict]:
    """The pause rule replayed over part B: after each try, does spent plus the forecast of what is left pass the ceiling?"""
    out = []
    for spec, mine in by(tries, "spec").items():
        names = [t["task"] for t in tasks if t["spec"] == spec]
        each, ceiling = forecasts[spec] / len(names), factor * forecasts[spec]
        spent, done, paused_at = 0.0, set(), None
        for row in sorted(mine, key=lambda r: r["started"]):
            spent += row["spent_usd"]
            done |= {row["task"]} if accepted(row) else set()
            if paused_at is None and spent + each * len(set(names) - done) > ceiling:
                paused_at = round(spent, 4)
        out.append({"spec": spec, "factor": factor, "forecast_usd": forecasts[spec], "spent_usd": round(spent, 4), "paused_at_usd": paused_at,
                    "paused": paused_at is not None, "overran": spent > ceiling})
    return out


def carried(calls: int, reads: list[int]) -> list[int]:
    """For content that entered the context with call `n` of `calls`: how many later calls sent it again."""
    return [calls - n for n in reads]


