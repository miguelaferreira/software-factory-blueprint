"""Core size: Z1 lines P12 adds, apart from tests, fixtures, adapters and measurement."""

from __future__ import annotations

import sys
from pathlib import Path

from common import ROOT, finish

HOME = ROOT / "prototypes" / "p12-package-path"
SRC = HOME / "src" / "p12"
GROUPS = {
    "mirror, rules, catalogue, name lists": ("mirror.py", "rules.py", "catalogue.py", "names.py", "lists.py", "upstream.py", "route.py", "edge.py", "service.py", "feed.py"),
    "typed request and approval": ("flow2.py", "assemble.py", "approvals.py", "evidence.py"),
    "security fast path": ("fastpath.py", "archdiff.py", "reviewer.py"),
    "gate lookup": ("gatecheck.py",)}
SUPPORT = ("backtest.py", "corpus.py", "fixtures.py", "lab.py", "measure.py", "snapshot.py", "testregistry.py", "__init__.py")
ADAPTERS = ("adapters/registry", "adapters/advisory_feed", "adapters/code_host")


def code_lines(path: Path) -> int:
    """Lines that are not blank and not only a comment. Docstrings count: they are how the rules are stated."""
    return sum(1 for line in path.read_text().splitlines() if line.strip() and not line.strip().startswith("#"))


def main() -> int:
    core = {name: sum(code_lines(SRC / f) for f in files) for name, files in GROUPS.items()}
    listed = {f for files in (*GROUPS.values(), SUPPORT) for f in files}
    return finish("core-size", {
        "core": core, "core_total": sum(core.values()), "in_the_cell": code_lines(SRC / "cell" / "factory-package"),
        "adapters": sum(code_lines(p) for f in ADAPTERS for p in (ROOT / f).rglob("*.py")), "test_support": sum(code_lines(SRC / f) for f in SUPPORT),
        "measurement": sum(code_lines(p) for f in ("measure", "bench", "scripts") for p in (HOME / f).glob("*.py")), "tests": sum(code_lines(p) for p in (HOME / "tests").glob("*.py")),
        "not_listed": sorted(p.name for p in SRC.glob("*.py") if p.name not in listed)})


if __name__ == "__main__":
    sys.exit(main())
