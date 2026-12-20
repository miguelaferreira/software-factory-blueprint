"""Small statistics for the measurement records: quantiles, proportions with an interval, paired comparisons."""

from __future__ import annotations

import math
import statistics

Z95 = 1.959964


def quantiles(values: list[float]) -> dict:
    """Median with p10 and p90 (the brief's spread), and the range."""
    values = sorted(v for v in values if v is not None)
    if not values:
        return {"n": 0}

    def at(q: float) -> float:
        position = q * (len(values) - 1)
        low, high = math.floor(position), math.ceil(position)
        return values[low] + (values[high] - values[low]) * (position - low)

    return {"n": len(values), "median": round(statistics.median(values), 4), "p10": round(at(0.10), 4),
            "p90": round(at(0.90), 4), "min": round(values[0], 4), "max": round(values[-1], 4)}


def proportion(successes: int, total: int) -> dict:
    """A share with its Wilson 95% interval."""
    if total <= 0:
        return {"n": 0}
    p = successes / total
    denominator = 1 + Z95 ** 2 / total
    centre = (p + Z95 ** 2 / (2 * total)) / denominator
    half = Z95 * math.sqrt(p * (1 - p) / total + Z95 ** 2 / (4 * total ** 2)) / denominator
    return {"n": total, "k": successes, "share": round(p, 4), "low": round(max(centre - half, 0.0), 4),
            "high": round(min(centre + half, 1.0), 4)}


def paired(first: dict[str, bool], second: dict[str, bool]) -> dict:
    """Two levels on the same questions: how many each got right that the other got wrong."""
    common = sorted(set(first) & set(second))
    return {"n": len(common),
            "both": sum(1 for k in common if first[k] and second[k]),
            "only_first": sum(1 for k in common if first[k] and not second[k]),
            "only_second": sum(1 for k in common if second[k] and not first[k]),
            "neither": sum(1 for k in common if not first[k] and not second[k])}


def ratios(pairs) -> list[float]:
    """numerator / denominator for every pair where both are known and the denominator is not zero."""
    return [numerator / denominator for numerator, denominator in pairs if numerator is not None and denominator]
