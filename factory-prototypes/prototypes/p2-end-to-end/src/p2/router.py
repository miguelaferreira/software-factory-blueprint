"""Which model a try runs on, and whether a failed task gets another (0169): three rules, fixed before the run."""

from __future__ import annotations

from dataclasses import dataclass, field

from p14.results import Finding

T2, T3 = "T2", "T3"
MODELS = {T2: "claude-sonnet-5-5", T3: "claude-opus-5-5"}  # checked 2026-12-22; `prices.json` holds what they cost
SMALL_MODEL = "claude-haiku-5-5"  # the pinned agent's own background model: in every cell's terms, its spend reported apart
EFFORT = "medium"  # said explicitly: the provider's default differs between the two models
# Per call. The agent asks for 128,000 by itself, and the session sets a call's whole limit aside: $2.56 on T3, twice at once,
# would end a $6 pilot after $0.90.
MAX_OUTPUT_TOKENS = 32_000
BUDGET_USD = {T2: 1.50, T3: 3.00}  # guess P2-G1: per try, wide on purpose
MOST_TRIES = 3  # guess P2-G4
OUT_OF_BUDGET, OUT_OF_TURNS, OUT_OF_TIME = "cut:budget", "cut:turns", "cut:time"


def signature(findings: list[Finding]) -> tuple[str, ...]:
    """What kind of rejection this is: the gates and codes, without locations."""
    return tuple(sorted({f"{f.gate}:{f.code}" for f in findings}))


@dataclass
class Escalation:
    """Start on `first`; a new kind of failure goes to T3; the same kind twice in a row, or three tries, parks."""

    first: str = T2
    failures: dict[str, list[tuple[str, ...]]] = field(default_factory=dict)

    def tier(self, task: str) -> str:
        """The tier the task's next try runs on."""
        return T3 if self.failures.get(task) else self.first

    def tries(self, task: str) -> int:
        return len(self.failures.get(task, []))

    def again(self, task: str, signature: tuple[str, ...]) -> bool:
        seen = self.failures.setdefault(task, [])
        seen.append(signature)
        return len(seen) < MOST_TRIES and (len(seen) < 2 or seen[-1] != seen[-2])


@dataclass
class OneTry:
    """Part A and the pairs: every task is one try on the tier it was made for, and nothing follows a failure."""

    tiers: dict[str, str]

    def tier(self, task: str) -> str:
        return self.tiers[task]

    def tries(self, task: str) -> int:
        return 0

    def again(self, task: str, signature: tuple[str, ...]) -> bool:
        return False
