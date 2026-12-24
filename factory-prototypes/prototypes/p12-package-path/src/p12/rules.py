"""Admission: a pure function from facts, rules and a time to a verdict (Z1; 0139). Nothing here opens a connection."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from adapters.registry.interface import PackageFacts, Release
from factory import events as ev

RULES_FILE = Path(__file__).with_name("rules.json")
RULES_ALONE, NEW_TO_REPOSITORY, NEW_TO_FACTORY, WIDELY_USED = "rules-alone", "new-to-repository", "new-to-factory", "widely-used"
SETTINGS = (RULES_ALONE, NEW_TO_REPOSITORY, NEW_TO_FACTORY, WIDELY_USED)
EVERY_VERSION = "*"
MIN_COMPARED = 5  # shorter names are one edit from too many others
SEPARATORS = re.compile(r"[-_./@~]+")
# What the operator's approval of a name lifts; one of a version lifts the script and the source-only rule. Neither lifts a
# reservation, a malware report or a cooldown (0139 point 4).
LIFTED_BY_NAME = frozenset({ev.CODE_NAME_HISTORY_SHORT, ev.CODE_NAME_RESEMBLES_POPULAR, ev.CODE_NEW_TO_REPOSITORY, ev.CODE_NAME_NOT_WIDELY_USED})


@dataclass(frozen=True)
class Rules:
    cooldown_days: float = 7
    history_days: float = 30
    min_releases: int = 2
    similarity: bool = True
    popular_top: int = 1000
    affixes: tuple[str, ...] = ()
    reserved: tuple[str, ...] = ()  # `@scope/` or `prefix-`: every name that starts with it
    allow_scripts: tuple[str, ...] = ()
    allow_source: tuple[str, ...] = ()
    allow_names: tuple[str, ...] = ()  # `ecosystem:name`, the operator's exceptions (0151); the same as an approval of the name
    new_names: str = RULES_ALONE

    def __post_init__(self):
        if self.new_names not in SETTINGS:
            raise ValueError(f"new_names is not one of {SETTINGS}")

    @classmethod
    def load(cls, path: Path = RULES_FILE) -> Rules:
        return cls(**{k: tuple(v) if isinstance(v, list) else v for k, v in json.loads(path.read_text()).items()})

    @property
    def digest(self) -> str:
        return hashlib.sha256(json.dumps(self.__dict__, sort_keys=True).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Verdict:
    status: str
    codes: tuple[str, ...] = ()  # every rule that failed, in the rules' order
    resembles: str = ""

    @property
    def code(self) -> str:
        return self.codes[0] if self.codes else ""


def instant(text: str) -> dt.datetime:
    found = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    return found if found.tzinfo else found.replace(tzinfo=dt.timezone.utc)


def _squashed(name: str) -> str:
    return SEPARATORS.sub("", name.lower())


def _shapes(text: str) -> set[str]:
    """The text and it with any one letter left out: two texts one edit or one swap apart share a shape."""
    return {text} | {text[:i] + text[i + 1:] for i in range(len(text))}


def _one_edit(a: str, b: str) -> bool:
    if a == b:
        return True
    if len(a) == len(b):
        differ = [i for i in range(len(a)) if a[i] != b[i]]
        return len(differ) == 1 or (len(differ) == 2 and differ[1] == differ[0] + 1
                                    and a[differ[0]] == b[differ[1]] and a[differ[1]] == b[differ[0]])
    short, long = sorted((a, b), key=len)
    return len(long) - len(short) == 1 and any(long[:i] + long[i + 1:] == short for i in range(len(long)))


class Popular:
    """The most-used names of one ecosystem, in order of use, indexed for likeness."""

    def __init__(self, names: list[str], affixes: tuple[str, ...] = ()):
        self.names = frozenset(names)
        self.affixes = affixes
        self._whole: dict[str, str] = {}
        self._shape: dict[str, list[str]] = {}
        for name in names:
            flat = _squashed(name)
            self._whole.setdefault(flat, name)
            if len(flat) >= MIN_COMPARED:
                for shape in _shapes(flat):
                    self._shape.setdefault(shape, []).append(name)

    def resembled(self, name: str) -> str:
        """The more-used name this one looks like, or "". Three tests: the same without separators or scope mark, one
        letter added, dropped, changed or swapped, and a well-known affix on a popular name."""
        if name in self.names:
            return ""
        flat = _squashed(name)
        if flat in self._whole:
            return self._whole[flat]
        if len(flat) >= MIN_COMPARED:
            for shape in _shapes(flat):
                for other in self._shape.get(shape, ()):
                    if _one_edit(flat, _squashed(other)):
                        return other
        parts = [p for p in SEPARATORS.split(name.lower()) if p]
        for kept in (parts[1:] if parts[0] in self.affixes else [], parts[:-1] if parts[-1] in self.affixes else []):
            if len(base := "".join(kept)) >= MIN_COMPARED and base in self._whole:
                return self._whole[base]
        return ""


@dataclass(frozen=True)
class Known:
    """What Z1 knows about a name besides the registry's document."""
    listed: bool = True
    malicious: frozenset[str] = frozenset()  # versions, or EVERY_VERSION
    withdrawn: frozenset[str] = frozenset()
    approved_name: bool = False
    widely_used: bool = False  # on the registry's list of most used names
    approved_versions: frozenset[str] = frozenset()
    fast_path: frozenset[str] = frozenset()  # versions the fast path admitted early (0141)
    popular: Popular = field(default_factory=lambda: Popular([]))


def name_codes(ecosystem: str, name: str, rules: Rules, known: Known) -> tuple[str, ...]:
    """The rules that need no registry document: a refusal here means nothing is asked outside."""
    codes = []
    if any(name.startswith(prefix) for prefix in rules.reserved):
        codes.append(ev.CODE_NAME_RESERVED)
    if not known.listed:
        codes.append(ev.CODE_NAME_NOT_ON_REGISTRY)
    if EVERY_VERSION in known.malicious:
        codes.append(ev.CODE_KNOWN_MALICIOUS)
    return tuple(codes)


def _days(since: str, now: dt.datetime) -> float:
    return (now - instant(since)).total_seconds() / 86400 if since else -1.0


def visible(facts: PackageFacts, now: dt.datetime) -> dict[str, Release]:
    """The releases that existed at `now`: a replay at a past date must not see later ones, and one without a publish
    time has no age to judge."""
    return {v: r for v, r in facts.releases.items() if r.published and instant(r.published) <= now}


def judge_all(facts: PackageFacts, rules: Rules, known: Known, now: dt.datetime) -> dict[str, Verdict]:
    """Rules 1 to 9 for every release there was at `now`. The rules about the name are worked out once."""
    seen = visible(facts, now)
    about_name = set(name_codes(facts.ecosystem, facts.name, rules, known))
    first = min((r.published for r in seen.values()), key=instant, default="")
    if _days(first, now) < rules.history_days or len(seen) < rules.min_releases:
        about_name.add(ev.CODE_NAME_HISTORY_SHORT)
    resembles = known.popular.resembled(facts.name) if rules.similarity else ""
    if resembles:
        about_name.add(ev.CODE_NAME_RESEMBLES_POPULAR)
    if known.approved_name:
        about_name -= LIFTED_BY_NAME
    return {version: _judge(facts.name, release, about_name, resembles, rules, known, now) for version, release in seen.items()}


def _judge(name: str, release: Release, about_name: set[str], resembles: str, rules: Rules, known: Known, now: dt.datetime) -> Verdict:
    codes = set(about_name)
    if release.version in known.malicious:
        codes.add(ev.CODE_KNOWN_MALICIOUS)
    if known.withdrawn & {release.version, EVERY_VERSION} or release.removed:
        codes.add(ev.CODE_VERSION_WITHDRAWN)
    approved = release.version in known.approved_versions
    if release.install_script and name not in rules.allow_scripts and not approved:
        codes.add(ev.CODE_INSTALL_SCRIPT)
    if not any(a.hash for a in release.built) and name not in rules.allow_source and not approved:
        codes.add(ev.CODE_NO_BUILT_PACKAGE)
    if _days(release.published, now) < rules.cooldown_days and release.version not in known.fast_path:
        codes.add(ev.CODE_COOLDOWN_ACTIVE)
    ordered = tuple(c for c in ev.RULE_ORDER if c in codes)
    return Verdict(ev.REFUSED if ordered else ev.ADMITTED, ordered, resembles)


def judge_direct(name: str, rules: Rules, known: Known, in_repository: bool, in_factory: bool) -> Verdict:
    """Rule 10, for a direct dependency that passed the others."""
    if rules.new_names == WIDELY_USED:
        fine = in_repository or known.approved_name or known.widely_used
        return Verdict(ev.ADMITTED) if fine else Verdict(ev.REFUSED, (ev.CODE_NAME_NOT_WIDELY_USED,))
    asks = {RULES_ALONE: False, NEW_TO_REPOSITORY: not in_repository, NEW_TO_FACTORY: not in_factory}[rules.new_names]
    if asks and not known.approved_name:
        return Verdict(ev.PENDING, (ev.CODE_NEW_TO_REPOSITORY,))
    return Verdict(ev.ADMITTED)
