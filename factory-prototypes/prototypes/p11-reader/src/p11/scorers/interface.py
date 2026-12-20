"""Content scorer contract (capability: an advisory score for instruction-like content; record
`p11-two-advisory-scorers-behind-one-interface`). A score feeds a label. It never blocks a delivery."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Score:
    value: float  # 0.0 (nothing found) to 1.0
    reasons: tuple[str, ...] = ()  # codes from the scorer's own fixed list; never page text
    known: bool = True  # False when the scorer could not read the text (too large, a failed call)


class Scorer(Protocol):
    name: str
    version: str

    def score(self, text: str) -> Score:
        ...
