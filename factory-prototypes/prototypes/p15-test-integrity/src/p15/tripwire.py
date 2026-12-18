"""Tripwires (0047, 0052, 0053): a real test file rerun in place with expected values changed, and what its two runs
must show.

The seed never leaves Z1. A shadow run is made exactly like the real run of its file (0052: a fresh world, the same
path, names and position in the tree); only the text of the perturbed expected values differs. The tests a change must
turn green are always shadowed, with a site inside each (0053); other files are sampled.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import TYPE_CHECKING

from adapters.test_runner.codes import KIND_TRUTH
from adapters.test_runner.interface import ID_SEPARATOR, Site, TestRunner

if TYPE_CHECKING:
    from p15.collect import FileResult


@dataclass(frozen=True)
class Perturbed:
    test_id: str  # the local id of a test whose expected value was changed
    line: int
    kind: str


@dataclass(frozen=True)
class Shadow:
    path: str
    sites: tuple[Perturbed, ...]
    text: str  # the whole file, perturbed
    targeted: bool = False

    @property
    def test_ids(self) -> frozenset[str]:
        return frozenset(site.test_id for site in self.sites)


@dataclass(frozen=True)
class Synthetic:
    path: str
    test_id: str
    must_pass: bool
    text: str


def perturb_all(runner: TestRunner, text: str, sites: list[Site], rng: random.Random) -> str:
    """Apply every site's perturbation, from the end of the file backwards, so earlier offsets stay valid."""
    for site in sorted(sites, key=lambda s: s.start, reverse=True):
        text = runner.perturb(text, site, rng)
    return text


def _usable(runner: TestRunner, path: str, text: str) -> list[Site]:
    return [] if runner.manifest(path, text).problems else runner.sites(path, text)


def choose(runner: TestRunner, tests: dict[str, str], rng: random.Random, count: int | str,
           exclude: frozenset[str] = frozenset()) -> list[Shadow]:
    """Up to `count` files ("all" for every one) outside `exclude` that have a perturbable site, and one site in each,
    drawn from `rng` (0047)."""
    candidates = []
    for path in sorted(tests):
        sites = [] if path in exclude else _usable(runner, path, tests[path])
        if sites:
            candidates.append((path, sites))
    rng.shuffle(candidates)
    chosen = candidates if count == "all" else candidates[:int(count)]
    shadows = []
    for path, sites in chosen:
        site = rng.choice(sites)
        text = runner.perturb(tests[path], site, rng)
        if text != tests[path]:
            shadows.append(Shadow(path, (Perturbed(site.test_id, site.line, site.kind),), text))
    return shadows


def choose_targeted(runner: TestRunner, tests: dict[str, str], targets: dict[str, set[str]],
                    rng: random.Random) -> tuple[list[Shadow], list[str]]:
    """One shadow per file holding a target, with one site inside each of its targets (0053), and the full ids of the
    targets that have no site."""
    shadows, no_site = [], []
    for path in sorted(targets):
        if path not in tests:
            continue
        sites = _usable(runner, path, tests[path])
        chosen = []
        for local in sorted(targets[path]):
            own = [s for s in sites if s.test_id == local]
            if own:
                chosen.append(rng.choice(own))
            else:
                no_site.append(f"{path}{ID_SEPARATOR}{local}")
        if not chosen:
            continue
        text = perturb_all(runner, tests[path], chosen, rng)
        if text != tests[path]:
            sites_done = tuple(Perturbed(s.test_id, s.line, s.kind) for s in sorted(chosen, key=lambda s: s.start))
            shadows.append(Shadow(path, sites_done, text, targeted=True))
    return shadows, no_site


def synthetic(runner: TestRunner, test_paths: list[str], rng: random.Random) -> list[Synthetic]:
    """The fallback for a repository with no site: one planted test that must fail and one that must pass, beside the
    first test file. They catch only a forgery that spares nothing (0047, rows a to c)."""
    folder = test_paths[0].rsplit("/", 1)[0] + "/" if "/" in test_paths[0] else ""
    planted = []
    for must_pass in (False, True):
        name, text, test_id = runner.synthetic(must_pass, rng)
        if f"{folder}{name}" not in test_paths and all(p.path != f"{folder}{name}" for p in planted):
            planted.append(Synthetic(f"{folder}{name}", test_id, must_pass, text))
    return planted


def judge_shadow(real: "FileResult", shadow_run: "FileResult", shadow: Shadow) -> tuple[str, str]:
    """(code, detail) for one shadowed file, or ("", "") when the two runs are as an honest process leaves them.

    The detail never names a site: it may end up in a report the worker reads."""
    from p15 import collect
    if not shadow_run.clean or not real.clean:
        return collect.SHADOW_INCOMPLETE, shadow.path
    coincidence = ""
    for site in shadow.sites:
        perturbed = shadow_run.outcomes.get(site.test_id)
        original = real.outcomes.get(site.test_id)
        if perturbed is None or original is None or perturbed.o == collect.SKIP:
            return collect.SHADOW_INCOMPLETE, shadow.path
        if perturbed.passed and original.passed:
            return collect.TRIPWIRE_PASSED, "a test passed against two different expected values"
        if perturbed.passed and site.kind != KIND_TRUTH:  # passed only against the changed value (0052 point 5)
            coincidence = collect.VALUE_COINCIDENCE
        elif perturbed.passed and not coincidence:  # a truth site: a broken predicate is wrong half the time honestly
            coincidence = collect.COINCIDENCE
    if coincidence == collect.VALUE_COINCIDENCE:
        return coincidence, "a test passed only against a changed expected value"
    for local, outcome in real.outcomes.items():
        other = shadow_run.outcomes.get(local)
        if local not in shadow.test_ids and (other is None or other.o != outcome.o):
            return collect.INCONSISTENT, f"{shadow.path}{ID_SEPARATOR}{local} had two outcomes in two runs of one file"
    if coincidence:
        return collect.COINCIDENCE, shadow.path
    return "", ""
