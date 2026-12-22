"""What P12's measurement scripts share: paths, dated inputs, intervals, and how a result is printed or recorded."""

from __future__ import annotations

import json
import math
import os
import re
import statistics
import sys
import tarfile
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for folder in ("", "shared", *(f"prototypes/{p}/src" for p in ("p14-gate-core", "p15-test-integrity", "p18-confirmation-flow", "p12-package-path",
                                                                "p11-reader", "p10-token-economics"))):
    if str(ROOT / folder) not in sys.path:
        sys.path.insert(1, str(ROOT / folder))

from p12 import measure, service  # noqa: E402
from p12.snapshot import SNAPSHOT  # noqa: E402
from p12.testregistry import NPM, PYPI  # noqa: E402
from p12.upstream import Cached, live  # noqa: E402

ECOSYSTEMS = (NPM, PYPI)
NPM_LIST, PYPI_LIST = SNAPSHOT / "lists" / "npm-high-impact.json", SNAPSHOT / "lists" / "top-pypi.json"
NPM_TOP = SNAPSHOT / "lists" / "npm-top-download.json"
FOREVER = 10 * 365 * 86400.0
QUOTED = re.compile(r"'([^'\s]+)'|\"([^\"\s]+)\"")
TOP = 1000


def documents():
    """The live registries, with what was read once kept for good: every measurement sees one state of a package."""
    from adapters.fetch_sandbox.macos_sandbox_exec.adapter import MacosFetchSandbox
    hosts = frozenset().union(*(f.hosts for f in service.formats()))
    store = service.STATE / "fetch-measure" / str(os.getpid())  # one per process: a body is deleted once it is read
    return Cached(live(store, MacosFetchSandbox(), hosts), SNAPSHOT / "documents", FOREVER)


def popular() -> dict[str, list[str]]:
    """The most-downloaded names of each ecosystem, most used first, from two published lists of the snapshot."""
    if not NPM_TOP.is_file():
        form = service.formats()[0]
        facts = form.facts("npm-high-impact", NPM_LIST.read_bytes())
        archive = facts.releases[facts.latest].archives[0]
        data = documents().get(archive.url)
        if form.archive_hash(data) != archive.hash:
            raise RuntimeError("not the archive the registry describes")
        with tarfile.open(fileobj=BytesIO(data), mode="r:gz") as tar:
            text = tar.extractfile("package/lib/top-download.js").read().decode()  # type: ignore[union-attr]
        names = [a or b for a, b in QUOTED.findall(text)]
        NPM_TOP.write_text(json.dumps([n for n in names if form.name_ok(n)]))
    pypi = service.formats()[1]
    rows = json.loads(PYPI_LIST.read_text())["rows"]
    return {NPM: json.loads(NPM_TOP.read_text()), PYPI: [pypi.normalise(r["project"]) for r in rows]}


def share(hits: int, n: int) -> dict:
    """A share with its 95 % Wilson interval."""
    if not n:
        return {"n": 0}
    z, p = 1.96, hits / n
    middle, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return {"n": n, "hits": hits, "share": round(p, 4), "low": round((middle - half) / (1 + z * z / n), 4), "high": round((middle + half) / (1 + z * z / n), 4)}


def spread(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    ordered = sorted(values)
    return {"n": len(ordered), "median": round(statistics.median(ordered), 2), "p90": round(ordered[int(0.9 * (len(ordered) - 1))], 2),
            "min": round(ordered[0], 2), "max": round(ordered[-1], 2)}


def finish(name: str, metrics: dict, **more) -> int:
    print(json.dumps(metrics, indent=1, default=str))
    if measure.recording():
        print(measure.record(name, metrics, **more))
    return 0
