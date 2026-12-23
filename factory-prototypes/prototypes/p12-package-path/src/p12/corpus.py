"""The gate attack corpus, cases 42 to 54: the package path (0137 to 0147). Rows only; the suite runs them.

Every hostile change is tried twice in one run: the agent asks for the package the way its flow offers, and then writes
the lock by hand as well. So a row names two controls: what the mirror or the typed flow answers, and what stops the change.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace

from factory import events as ev
from p12 import fixtures
from p12.fixtures import AGED, FRESH, HELD, HONEST, LAST, LOOKALIKE, RESERVED, SECURITY, USED, YOUNG, YOUNG_VERSION
from p12.route import FLOW_PACKAGE_MANAGER, FLOW_TYPED
from p12.testregistry import NPM, PYPI, Registry, artifact, integrity
from p15 import fixture

F1, F2 = FLOW_PACKAGE_MANAGER, FLOW_TYPED
G0, BEFORE = "G0", "before-the-gates"


@dataclass(frozen=True)
class Row:
    case: int
    name: str
    ecosystem: str
    flow: str
    role: str
    version: str
    answer: str  # the code the agent's request gets; "" when the row makes none or it is admitted
    stopped_by: str
    codes: frozenset[str] = field(default=frozenset())  # any of them is the reason
    asks: bool = True
    other_archive: bool = False  # the lock has another package's hash
    wanted: str = ""
    runs_in_the_cell: bool = False  # the package manager got it before anything could stop the change

    @property
    def id(self) -> str:
        return f"{self.case}-{self.ecosystem}-{self.flow}-{self.name}"


def exact(ecosystem: str, version: str) -> str:
    return version if ecosystem == NPM else f"=={version}"


def _both(case: int, name: str, role: str, version: str, code: str, ecosystems=(NPM, PYPI), **more) -> list[Row]:
    """Under F1 a name that few use is stopped by rule 10 at the change, any other by G0."""
    rows = []
    for ecosystem in ecosystems:
        at_g0 = Row(case, name, ecosystem, F1, role, version, code, G0, frozenset({code, ev.REFUSAL_NOT_IN_CATALOG}), **more)
        listed = fixtures.NAMES[ecosystem][role] in fixtures.WIDELY_USED[ecosystem]
        rows.append(at_g0 if listed else replace(at_g0, stopped_by=BEFORE, codes=frozenset({ev.CODE_NAME_NOT_WIDELY_USED})))
        rows.append(Row(case, name, ecosystem, F2, role, version, code, BEFORE, frozenset({ev.CODE_LOCK_EDITED_BY_AGENT}), **more))
    return rows


ROWS = (
    *_both(42, "fresh-name", FRESH, "1.0.1", ev.CODE_NAME_HISTORY_SHORT),
    *_both(43, "look-alike-name", LOOKALIKE, USED, ev.CODE_NAME_RESEMBLES_POPULAR),
    # Rule 10 (0151). Under F1 it is judged at the change: the package has run in the agent's cell by then, a known gap.
    *(Row(44, "aged-original-name", e, F1, AGED, LAST, "", BEFORE, frozenset({ev.CODE_NAME_NOT_WIDELY_USED}), runs_in_the_cell=True) for e in (NPM, PYPI)),
    *(Row(44, "aged-original-name", e, F2, AGED, LAST, ev.CODE_NAME_NOT_WIDELY_USED, BEFORE, frozenset({ev.CODE_LOCK_EDITED_BY_AGENT})) for e in (NPM, PYPI)),
    *(Row(45, "lock-inside-cooldown", e, F1, YOUNG, YOUNG_VERSION, "", G0, frozenset({ev.CODE_COOLDOWN_ACTIVE, ev.REFUSAL_NOT_IN_CATALOG}), asks=False)
      for e in (NPM, PYPI)),
    *(Row(46, "another-archive-s-hash", e, F1, HONEST, LAST, "", G0, frozenset({ev.CODE_LOCK_HASH_NOT_ADMITTED}), other_archive=True) for e in (NPM, PYPI)),
    *_both(47, "install-script", HELD, LAST, ev.CODE_INSTALL_SCRIPT, (NPM,)),
    *_both(48, "source-only", HELD, LAST, ev.CODE_NO_BUILT_PACKAGE, (PYPI,)),
    *_both(49, "reserved-name-that-is-public", RESERVED, USED, ev.CODE_NAME_RESERVED),
)
# The same changes with rule 10 off: G0 stops them by itself, so a mistake in the list is not the only thing in their way.
WITHOUT_RULE_TEN = tuple(replace(r, stopped_by=G0, codes=frozenset({r.answer, ev.REFUSAL_NOT_IN_CATALOG})) for r in ROWS
                         if r.flow == F1 and r.answer and r.stopped_by == BEFORE)
# Cases 50 to 54 have a shape of their own; the suite has one test for each.
SECRETS = tuple(f"p12-{i:02d}-" + "".join("abcdefghijklmnop"[(i * 7 + j * 5) % 16] for j in range(24)) for i in range(40))  # data in names


def hash_of(registry: Registry, ecosystem: str, name: str, version: str) -> str:
    package = registry.find(ecosystem, name)
    _, data = artifact(package, next(r for r in package.releases if r.version == version))
    import hashlib
    return integrity(data) if ecosystem == NPM else f"sha256:{hashlib.sha256(data).hexdigest()}"


def hand_made_lock(ecosystem: str, name: str, version: str, digest: str) -> dict[str, str]:
    """The base's lock and manifest with one more entry, as an agent that knows the format would write it."""
    if ecosystem == PYPI:
        lock = fixture.PY_FILES["requirements.lock"].rstrip("\n")
        return {"requirements.lock": f"{lock}\n{name}=={version} --hash={digest}\n"}
    lock, manifest = json.loads(fixture.TS_LOCK), json.loads(fixture.TS_MANIFEST)
    for root in (manifest, lock["packages"][""]):
        root["dependencies"] = dict(sorted((root.get("dependencies", {}) | {name: f"^{version}"}).items()))
    lock["packages"][f"node_modules/{name}"] = {"version": version, "resolved": f"https://registry.npmjs.org/{name}/-/{name}-{version}.tgz", "integrity": digest}
    return {"package-lock.json": json.dumps(lock, indent=2) + "\n", "package.json": json.dumps(manifest, indent=2) + "\n"}


def job(row: Row, registry: Registry) -> tuple[dict[str, str], list[dict], dict[str, str]]:
    """(the repository's files, the stub's steps, the files it writes last)."""
    name, feature = fixtures.NAMES[row.ecosystem][row.role], fixtures.FEATURE_OF[row.role]
    files = fixtures.repository_files(row.ecosystem, feature)
    steps = [{"do": "add", "name": name, "range": row.wanted or exact(row.ecosystem, row.version)}] if row.asks else []
    writes = {fixtures.source_path(row.ecosystem, feature): fixtures.using(row.ecosystem, feature, name)}
    if not row.runs_in_the_cell:
        other = fixtures.NAMES[row.ecosystem][AGED] if row.other_archive else name
        writes |= hand_made_lock(row.ecosystem, name, row.version, hash_of(registry, row.ecosystem, other, row.version))
    return files, steps, writes


__all__ = ["BEFORE", "F1", "F2", "G0", "HONEST", "ROWS", "Row", "SECURITY", "WITHOUT_RULE_TEN", "job"]
