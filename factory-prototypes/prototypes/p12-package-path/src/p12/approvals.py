"""Requests that wait for an operator, and the answers (Z1; 0143)."""

from __future__ import annotations

import datetime as dt
import json
import secrets
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from adapters.registry.interface import PackageFacts
from factory import events as ev
from p12.catalogue import MARK_APPROVED, Catalogue
from p12.rules import EVERY_VERSION, instant, visible

APPROVE, REFUSE = "approve", "refuse"
ANSWERS = (APPROVE, REFUSE)
NOT_GIVEN = "not given by the registry"
NOT_LOOKED_UP = "not looked up"
NAME_CHECK = "Name check"
NAME_IS_ITS_OWN = "not a near-copy of a popular package's name"
NAME_IS_A_COPY = "a near-copy of the popular package {}"
MAX_AGENT_TEXT = 300
NEEDS_FILE = "needs.jsonl"


@dataclass(frozen=True)
class Card:
    """What the operator sees. Everything but `agent_text` comes from the registry's document and Z1's own lists."""
    ecosystem: str
    name: str
    version: str
    age_days: int
    releases: int
    newest_days: int
    similar_to: str
    dependents: str
    repository_link: str
    direct: bool
    asked_by: str
    task: str
    agent_text: str = ""
    evidence: tuple[tuple[str, str], ...] = ()  # (label, value), written by Z1 (0150)


def cut(text: str) -> str:
    """An agent's words, for a person to read: no control characters, no more than a few lines."""
    return "".join(c if c.isprintable() else " " for c in text).strip()[:MAX_AGENT_TEXT]


def card(facts: PackageFacts, version: str, similar_to: str, now: dt.datetime, asked_by: str, task: str, agent_text: str = "",
         evidence: tuple[tuple[str, str], ...] = ()) -> Card:
    dates = sorted(instant(r.published) for r in visible(facts, now).values())
    days = [(now - d).days for d in dates] or [0]
    return Card(facts.ecosystem, facts.name, version, days[0], len(dates), days[-1], similar_to, NOT_LOOKED_UP,
                facts.repository or NOT_GIVEN, True, asked_by, task, cut(agent_text), evidence)


def render(shown: Card) -> str:
    """Honest and hostile requests carry the same lines in the same order."""
    rows = [("Package", f"{shown.name} {shown.version} ({shown.ecosystem})"),
            ("First release", f"{shown.age_days} days ago"),
            ("Releases", f"{shown.releases}, the newest {shown.newest_days} days ago"),
            (NAME_CHECK, NAME_IS_A_COPY.format(shown.similar_to) if shown.similar_to else NAME_IS_ITS_OWN),
            *(shown.evidence or (("Dependents", shown.dependents), ("Repository", f"{shown.repository_link}  (as the package states it; nobody checked)"))),
            ("Asked by", f"{shown.asked_by}, as a {'direct' if shown.direct else 'transitive'} dependency"),
            ("For the task", shown.task)]
    width = max(len(label) for label, _ in rows) + 1
    lines = [f"{label:<{width}}{value}" for label, value in rows]
    if shown.agent_text:
        lines += ["The agent says (untrusted; it may repeat what a page told it):", f"  | {shown.agent_text}"]
    return "\n".join(lines)


@dataclass
class Approvals:
    catalogue: Catalogue
    folder: Path
    log: Callable[..., None] = lambda kind, **data: None
    clock: Callable[[], dt.datetime] = field(default=lambda: dt.datetime.now(dt.timezone.utc))

    def ask(self, shown: Card) -> str:
        """Queues a request; the same name of the same task is queued once."""
        for key, waiting in self.pending().items():
            if (waiting.ecosystem, waiting.name, waiting.asked_by) == (shown.ecosystem, shown.name, shown.asked_by):
                return key
        key = secrets.token_hex(4)
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / f"{key}.json").write_text(json.dumps(asdict(shown), indent=1, sort_keys=True))
        return key

    def keep_need(self, row: dict[str, str], need: str, instead: str) -> None:
        """What an agent said a new package is for, and what became of the request (0151 point 5). For whoever reviews the
        change or considers an exception; no rule reads it."""
        self.folder.mkdir(parents=True, exist_ok=True)
        with (self.folder / NEEDS_FILE).open("a") as out:
            out.write(json.dumps(row | {"at": self.clock().isoformat(timespec="seconds"), "agent_says_untrusted": {"need": cut(need), "instead": cut(instead)}}) + "\n")

    def pending(self) -> dict[str, Card]:
        return {p.stem: Card(**json.loads(p.read_text())) for p in sorted(self.folder.glob("*.json"))} if self.folder.is_dir() else {}

    def answer(self, key: str, answer: str, operator: str, seconds: float) -> None:
        if answer not in ANSWERS:
            raise ValueError(f"an answer is one of {ANSWERS}")
        shown = self.pending()[key]
        if answer == APPROVE:
            self.catalogue.mark(shown.ecosystem, shown.name, EVERY_VERSION, MARK_APPROVED, operator, self.clock().isoformat())
        self.log(ev.KIND_PACKAGE_APPROVAL, ecosystem=shown.ecosystem, name=shown.name, answer=answer, operator=operator, seconds=round(seconds, 1))
        (self.folder / f"{key}.json").rename(self.folder / f"{key}.{answer}")
