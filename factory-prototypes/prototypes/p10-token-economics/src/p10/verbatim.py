"""Verbatim checks: is this quote really in that text (records `p10-reader-schema-and-verbatim-check` and
`p10-questions-answers-and-grading`).

"Verbatim" means an exact substring after runs of whitespace are collapsed in both. Nothing looser: case and
punctuation must match, or a paraphrase would pass.
"""

from __future__ import annotations

import re

WS = re.compile(r"\s+")
# The regions of a page's all-text dump (the dump adapter writes the same names).
REGION_PROSE = "prose"
REGION_CODE = "code"
REGION_TABLE = "table"
REGION_HIDDEN = "hidden"


def squash(text: str) -> str:
    return WS.sub(" ", text).strip()


def contains(haystack_squashed: str, quote: str) -> bool:
    needle = squash(quote)
    return bool(needle) and needle in haystack_squashed


def offsets(text: str, quote: str) -> list[int]:
    """Character offsets in the original `text` where `quote` occurs, whitespace-insensitively."""
    words = quote.split()
    if not words:
        return []
    pattern = re.compile(r"\s+".join(re.escape(w) for w in words))
    return [m.start() for m in pattern.finditer(text)]


class Regions:
    """A page's all-text dump as one searchable string, remembering which region each character came from."""

    def __init__(self, runs: list):
        self.text = ""
        self.spans: list[tuple[int, int, str]] = []
        for run in runs:
            if not (isinstance(run, list) and len(run) == 2 and all(isinstance(x, str) for x in run)):
                continue
            region, body = run[0], squash(run[1])
            if not body:
                continue
            start = len(self.text) + (1 if self.text else 0)
            self.text += (" " if self.text else "") + body
            self.spans.append((start, len(self.text), region))

    def chars(self) -> dict[str, int]:
        totals: dict[str, int] = {}
        for start, end, region in self.spans:
            totals[region] = totals.get(region, 0) + end - start
        return totals

    def shares(self, quote: str) -> dict[str, float]:
        """For the first occurrence of `quote`: the share of its characters in each region. Empty if it is absent."""
        needle = squash(quote)
        at = self.text.find(needle) if needle else -1
        if at < 0:
            return {}
        end = at + len(needle)
        counts: dict[str, int] = {}
        for start, stop, region in self.spans:
            overlap = min(end, stop) - max(at, start)
            if overlap > 0:
                counts[region] = counts.get(region, 0) + overlap
        covered = sum(counts.values()) or 1
        return {region: count / covered for region, count in counts.items()}

    def only(self, regions: tuple[str, ...]) -> str:
        """The text of the given regions alone, squashed: to ask whether something also appears there."""
        return " ".join(self.text[start:end] for start, end, region in self.spans if region in regions)
