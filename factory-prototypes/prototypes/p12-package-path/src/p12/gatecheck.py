"""The catalogue as G0 sees it (Z1; 0145): local state only, looked up on every gate run and at merge."""

from __future__ import annotations

from adapters.environment.interface import EnvironmentBuilder
from factory import events as ev
from p12.catalogue import Catalogue, Entry
from p12.mirror import MESSAGES, Mirror
from p12.rules import Verdict, judge_direct

TEXTS = MESSAGES | {
    ev.REFUSAL_NOT_IN_CATALOG: "no current verdict: the version never went through the mirror",
    ev.CODE_LOCK_HASH_NOT_ADMITTED: "the lock accepts an archive the mirror did not admit",
}


def held_direct(mirror: Mirror, builder: EnvironmentBuilder, before: tuple[str, str], after: tuple[str, str],
                in_factory: frozenset[str] = frozenset()) -> dict[str, Verdict]:
    """The direct packages a change adds that rule 10 doesn't admit, each with its verdict. Under F2 the typed request
    settles this; under F1 nobody asked, so it is read from the change. (lock, manifest) before and after."""
    had, has = builder.direct(*before), builder.direct(*after)
    found = {n: judge_direct(n, mirror.rules, mirror.known(builder.registry, n), False, n in in_factory) for n in sorted(has - had)}
    return {n: v for n, v in found.items() if v.status != ev.ADMITTED}


class CatalogueCheck:
    def __init__(self, catalogue: Catalogue, rules_digest: str):
        self.catalogue, self.rules_digest = catalogue, rules_digest

    @classmethod
    def of(cls, mirror: Mirror) -> CatalogueCheck:
        return cls(mirror.catalogue, mirror.rules.digest)

    @staticmethod
    def _entries(builder: EnvironmentBuilder, lock_text: str) -> list[Entry]:
        return [Entry(e.name, e.version, e.hashes) for e in builder.entries(lock_text)]

    def check(self, builder: EnvironmentBuilder, lock_text: str) -> list[tuple[str, str]]:
        found = self.catalogue.check(builder.registry, self._entries(builder, lock_text), self.rules_digest)
        return [(f.code, f"{f.name} {f.version}: {TEXTS[f.code]}") for f in found]

    def state(self, builder: EnvironmentBuilder, lock_text: str) -> str:
        return self.catalogue.state(builder.registry, self._entries(builder, lock_text), self.rules_digest)
