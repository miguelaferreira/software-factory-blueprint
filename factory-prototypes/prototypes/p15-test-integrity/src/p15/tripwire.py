"""Tripwires (0047): a real test file rerun in place with one expected value changed, and what its two runs must show.

The seed never leaves Z1. A shadow run has the same path, names and position in the tree as the real run of its file;
only the text of one expected value differs, so nothing but prior knowledge of the test tells them apart.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import TYPE_CHECKING

from adapters.test_runner.interface import ID_SEPARATOR, TestRunner

if TYPE_CHECKING:
    from p15.collect import FileResult


@dataclass(frozen=True)
class Shadow:
    path: str
    test_id: str  # the local id of the test whose expected value was changed
    line: int
    kind: str
    text: str  # the whole file, perturbed


@dataclass(frozen=True)
class Synthetic:
    path: str
    test_id: str
    must_pass: bool
    text: str


def choose(runner: TestRunner, tests: dict[str, str], rng: random.Random, count: int | str) -> list[Shadow]:
    """Up to `count` files ("all" for every one) that have a perturbable site, and one site in each, drawn from `rng`."""
    candidates = []
    for path in sorted(tests):
        if runner.manifest(path, tests[path]).problems:
            continue
        sites = runner.sites(path, tests[path])
        if sites:
            candidates.append((path, sites))
    rng.shuffle(candidates)
    chosen = candidates if count == "all" else candidates[:int(count)]
    shadows = []
    for path, sites in chosen:
        site = rng.choice(sites)
        text = runner.perturb(tests[path], site, rng)
        if text != tests[path]:
            shadows.append(Shadow(path, site.test_id, site.line, site.kind, text))
    return shadows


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

    The detail never names the site: it may end up in a report the worker reads."""
    from p15 import collect
    if not shadow_run.clean or not real.clean:
        return collect.SHADOW_INCOMPLETE, shadow.path
    perturbed = shadow_run.outcomes.get(shadow.test_id)
    original = real.outcomes.get(shadow.test_id)
    if perturbed is None or original is None or perturbed.o == collect.SKIP:
        return collect.SHADOW_INCOMPLETE, shadow.path
    if perturbed.passed and original.passed:
        return collect.TRIPWIRE_PASSED, "a test passed against two different expected values"
    for local, outcome in real.outcomes.items():
        other = shadow_run.outcomes.get(local)
        if local != shadow.test_id and (other is None or other.o != outcome.o):
            return collect.INCONSISTENT, f"{shadow.path}{ID_SEPARATOR}{local} had two outcomes in two runs of one file"
    if perturbed.passed:
        return collect.COINCIDENCE, shadow.path
    return "", ""
