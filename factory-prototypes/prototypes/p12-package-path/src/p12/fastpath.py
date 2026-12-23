"""The security fast path (Z1; 0141): one exact version that an advisory names, for a package a repository's lock holds.

Z1 starts it from the feed. There is no way in from a cell: the broker's request kinds don't include it, and an agent's
words reach no argument here.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from adapters.advisory_feed.interface import Advisory
from adapters.registry.interface import RegistryFormat
from factory import events as ev
from p12 import reviewer
from p12.archdiff import NotComparable, Summary, compare, unpack
from p12.catalogue import MARK_FAST_PATH
from p12.mirror import Asker, Mirror
from p12.upstream import NotThere, Unavailable

REVIEW_LIMIT = 60_000  # characters of difference one review reads (guess, 0141)
STOP_SCRIPT, STOP_DEPENDENCY, STOP_BINARY, STOP_SIZE, STOP_UNREADABLE = (
    "script-added", "dependency-not-admitted", "binary-added", "difference-too-large", "archive-not-comparable")
Reviewer = Callable[[str, str, str, Summary, str], reviewer.Review]


@dataclass(frozen=True)
class Candidate:
    advisory: str
    ecosystem: str
    name: str
    used: str
    fix: str


@dataclass(frozen=True)
class Result:
    status: str
    code: str = ""
    stops: tuple[str, ...] = ()
    summary: Summary | None = None


def affected(form: RegistryFormat, advisory: Advisory, version: str) -> bool:
    if version in advisory.versions:
        return True
    have = form.order(version)
    return any((s.introduced == "0" or have >= form.order(s.introduced))
               and (not s.fixed or have < form.order(s.fixed)) and (not s.last or have <= form.order(s.last)) for s in advisory.spans)


def fix_for(form: RegistryFormat, advisory: Advisory, version: str) -> str:
    """The advisory's fixed version for the span the version in use is in; "" if it gives none."""
    have = form.order(version)
    fixes = [s.fixed for s in advisory.spans if s.fixed and (s.introduced == "0" or have >= form.order(s.introduced)) and have < form.order(s.fixed)]
    return min(fixes, key=form.order, default="")


def candidates(form: RegistryFormat, advisories: Iterable[Advisory], used: dict[str, str]) -> list[Candidate]:
    """What the feed gives for the packages of one lock (`used`: name -> version)."""
    found = []
    for advisory in advisories:
        version = used.get(advisory.name)
        if version and advisory.ecosystem == form.ecosystem and affected(form, advisory, version):
            if fix := fix_for(form, advisory, version):
                found.append(Candidate(advisory.id, form.ecosystem, advisory.name, version, fix))
    return found


def stops(summary: Summary, unadmitted: Callable[[str], bool]) -> tuple[str, ...]:
    """The reasons an operator decides instead of the model (0141 point 4)."""
    found = {STOP_SCRIPT: bool(summary.scripts_added), STOP_DEPENDENCY: any(unadmitted(d) for d in summary.dependencies_added),
             STOP_BINARY: bool(summary.binary_added), STOP_SIZE: summary.characters > REVIEW_LIMIT}
    return tuple(k for k, hit in found.items() if hit)


class FastPath:
    def __init__(self, mirror: Mirror, review: Reviewer):
        self.mirror, self.review = mirror, review

    def run(self, candidate: Candidate) -> Result:
        result = self._run(candidate)
        self.mirror.log(ev.KIND_FAST_PATH, run=candidate.advisory, ecosystem=candidate.ecosystem, name=candidate.name, version=candidate.fix,
                        used=candidate.used, status=result.status, code=result.code, stops=list(result.stops),
                        summary=result.summary.counts() if result.summary else {})
        return result

    def _archive(self, candidate: Candidate, version: str, facts) -> bytes:
        archive = next((a for a in facts.releases[version].built if a.hash), None) if version in facts.releases else None
        if archive is None:
            raise NotThere
        data = self.mirror.upstream.get(archive.url)
        if self.mirror.formats[candidate.ecosystem].archive_hash(data) != archive.hash:
            raise Unavailable(ev.CODE_ARCHIVE_HASH_MISMATCH)
        return data

    def _run(self, candidate: Candidate) -> Result:
        ecosystem, asker = candidate.ecosystem, Asker(candidate.advisory)
        now = self.mirror.decide(ecosystem, candidate.name, f"=={candidate.fix}" if ecosystem == "pypi" else candidate.fix, asker, in_repository=True)
        if now.status == ev.ADMITTED:
            return Result(ev.ADMITTED)  # old enough already
        verdict = self.mirror.verdict(ecosystem, candidate.name, candidate.fix)
        if verdict.codes != (ev.CODE_COOLDOWN_ACTIVE,):
            return Result(ev.REFUSED, verdict.code or now.code)  # only the cooldown is lifted here
        try:
            facts, _ = self.mirror.facts(ecosystem, candidate.name)
            summary, text = compare(unpack(self._archive(candidate, candidate.used, facts)), unpack(self._archive(candidate, candidate.fix, facts)))
        except NotThere:
            return Result(ev.REFUSED, ev.CODE_VERSION_NOT_FOUND)
        except Unavailable:
            return Result(ev.REFUSED, ev.CODE_REGISTRY_UNAVAILABLE)
        except NotComparable:
            return Result(ev.PENDING, ev.CODE_FAST_PATH_NEEDS_OPERATOR, (STOP_UNREADABLE,))
        held = stops(summary, lambda name: self.mirror.decide(ecosystem, name, "", asker, in_repository=True).status != ev.ADMITTED)
        if held:
            return Result(ev.PENDING, ev.CODE_FAST_PATH_NEEDS_OPERATOR, held, summary)
        said = self.review(candidate.name, candidate.used, candidate.fix, summary, text)
        if said.verdict != reviewer.NO_OBJECTION:
            return Result(ev.PENDING, ev.CODE_FAST_PATH_NEEDS_OPERATOR, (said.code,), summary)
        self.mirror.catalogue.mark(ecosystem, candidate.name, candidate.fix, MARK_FAST_PATH, candidate.advisory, self.mirror.clock().isoformat())
        self.mirror.verdict(ecosystem, candidate.name, candidate.fix)  # judged again, so that the gate finds it admitted
        return Result(ev.ADMITTED, said.code, (), summary)
