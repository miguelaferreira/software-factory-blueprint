"""The protected tests on a base tree (0049): what passes there, what is pending, and what each test's text was.

A pure function of (base tree, gate set, environment), so it is run once and cached under those three. G2 compares
every candidate with it: nothing that passes on the base may stop passing, and a test that is red on the base may
stay red until its feature lands.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import secrets
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from adapters.test_runner.interface import ID_SEPARATOR, FileManifest
from p14.gitutil import Scratch
from p15 import collect
from p15.suite import Suite

GATE = "base"


class BaseNotVerified(RuntimeError):
    """The base's own run was not `verified`: nothing can be compared with it."""


class BaseCoverageFailed(RuntimeError):
    """The base's coverage run failed or was incomplete (0063): never cached, never read as "no coverage"."""


BASE_COVERAGE_FAILED = "base-coverage-failed"


@dataclass
class Baseline:
    tree: str
    outcomes: dict[str, str]  # full test id -> outcome
    bodies: dict[str, str]  # full test id -> hash of the test's own text
    shared: dict[str, str]  # test file -> hash of the rest of its text
    coverage: dict[str, list[int]] | None = None  # advisory (0050); filled in when G3 first needs it
    file_coverage: dict[str, dict[str, list[int]]] | None = None  # test file -> source -> lines ran (0060)
    wall_s: float = 0.0
    cached: bool = False
    path: Path | None = field(default=None, repr=False)

    def passes(self, test_id: str) -> bool:
        return self.outcomes.get(test_id) == collect.PASS

    def save(self) -> None:
        data = {k: getattr(self, k) for k in ("tree", "outcomes", "bodies", "shared", "coverage", "file_coverage", "wall_s")}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        whole = self.path.with_name(f"{self.path.name}.{secrets.token_hex(4)}")  # another gate run may be reading it
        whole.write_text(json.dumps(data, sort_keys=True))
        whole.replace(self.path)


def manifest_index(manifests: dict[str, FileManifest]) -> tuple[dict[str, str], dict[str, str]]:
    bodies = {f"{m.path}{ID_SEPARATOR}{local}": digest for m in manifests.values() for local, digest in m.bodies.items()}
    return bodies, {m.path: m.shared for m in manifests.values()}


def changed_tests(base: Baseline, manifests: dict[str, FileManifest]) -> tuple[set[str], set[str]]:
    """(new or changed test ids, removed test ids) of a candidate against its base. A test is unchanged when its own
    text and the rest of its file's text are both what they were."""
    bodies, shared = manifest_index(manifests)
    changed = {i for i, digest in bodies.items() if base.bodies.get(i) != digest
               or base.shared.get(i.split(ID_SEPARATOR)[0]) != shared[i.split(ID_SEPARATOR)[0]]}
    return changed, set(base.bodies) - set(bodies)


def own_changes(base: Baseline, manifests: dict[str, FileManifest]) -> set[str]:
    """The test ids that are new, or whose own text differs from the base's (0059). A test whose own text is the same
    but whose file changed elsewhere is only affected: G2 judges it like an unchanged test, and red-first and
    characterisation do not apply to it."""
    bodies, _shared = manifest_index(manifests)
    return {i for i, digest in bodies.items() if base.bodies.get(i) != digest}


def touched_lines(old: str, new: str) -> set[int]:
    """The base-side lines (1-based) a change rewrites or deletes, and for an insertion the base lines on either side of
    it (0060): the lines whose base coverage says which tests could notice the change."""
    old_lines, found = old.splitlines(), set()
    for tag, i1, i2, _j1, _j2 in difflib.SequenceMatcher(None, old_lines, new.splitlines(), autojunk=False).get_opcodes():
        if tag in ("replace", "delete"):
            found.update(range(i1 + 1, i2 + 1))
        elif tag == "insert":
            found.update(n for n in (i1, i1 + 1) if 1 <= n <= len(old_lines))
    return found


def regression_files(base: Baseline, touched: dict[str, set[int]]) -> list[tuple[str, int]]:
    """Test files whose base run executed a touched line, with how many, most first (0060)."""
    hits = []
    for test_file, sources in (base.file_coverage or {}).items():
        count = sum(len(touched.get(src.lstrip("/"), set()) & set(lines)) for src, lines in sources.items())
        if count:
            hits.append((test_file, count))
    return sorted(hits, key=lambda item: (-item[1], item[0]))


def tree_files(scratch: Scratch, tree: str) -> dict[str, str]:
    """Every regular file of a tree that is text, by path."""
    found = {}
    for mode, kind, sha, raw in scratch.listing(tree):
        if kind == "blob" and mode in ("100644", "100755"):
            try:
                found[raw.decode()] = scratch.blob(sha).decode()
            except UnicodeDecodeError:
                continue
    return found


def cache_file(cache_dir: Path, tree: str, gate_set: str, environment: str) -> Path:
    name = hashlib.sha256(f"{tree}\0{gate_set}\0{environment}".encode()).hexdigest()
    return cache_dir / f"{name}.json"


def base_run(suite: Suite, scratch: Scratch, base_tree: str, cache_dir: Path, gate_set: str, environment: str,
             work_root: Path, *, coverage: bool = False) -> Baseline:
    path = cache_file(cache_dir, base_tree, gate_set, environment)
    base = None
    if path.is_file():
        base = Baseline(**json.loads(path.read_text()), cached=True, path=path)
        if not coverage or (base.coverage is not None and base.file_coverage is not None):
            return base
    work = work_root / f"base-{base_tree[:12]}-{secrets.token_hex(4)}"  # 0063: a name never reused
    try:
        scratch.export(base_tree, work)
        tests = suite.tests_of(tree_files(scratch, base_tree))
        done, run = suite.collect(tests, work, GATE, shadow=not coverage, coverage=coverage)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if coverage and (run.error or done.incomplete):  # 0063: fail closed, cache nothing
        raise BaseCoverageFailed(run.error or "; ".join(f"{c}: {d}" for c, d in done.incomplete[:3]))
    if coverage and base is not None:  # only the advisory part was missing
        base.coverage = {file: sorted(lines) for file, lines in done.coverage.items()}
        base.file_coverage = {test: {src: sorted(lines) for src, lines in sources.items()} for test, sources in done.file_coverage.items()}
        base.save()
        return base
    if tests and done.integrity != collect.INTEGRITY_VERIFIED:
        raise BaseNotVerified(f"{done.integrity}: {(done.violations + done.incomplete + done.inconsistent + done.manifest_problems)[:3]}")
    bodies, shared = manifest_index({p: suite.eco.runner.manifest(p, t) for p, t in tests.items()})
    base = Baseline(base_tree, {i: o.o for i, o in done.outcomes.items()}, bodies, shared, None, None, round(run.wall_s, 3), False, path)
    base.save()
    return base
