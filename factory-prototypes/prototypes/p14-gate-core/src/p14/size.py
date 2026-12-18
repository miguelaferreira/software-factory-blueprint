"""How big is the gate runner core? P14's own question, answered by counting.

"Code lines" are lines that carry a statement or a definition: no blank lines, no comments, no docstrings.
"Lines" are physical lines. The core is the Z1 code of G0, the G1 and G2 drivers, hashing, the merge
function and the remote's hook; adapters, tests and the fixtures are counted apart, and so is what P14
added to shared/ (the factory test command), where the core grew beyond its own folder.
"""

from __future__ import annotations

import ast
import io
import json
import subprocess
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
P14 = ROOT / "prototypes" / "p14-gate-core"
SRC = P14 / "src" / "p14"
IGNORED_TOKENS = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING,
                  tokenize.ENDMARKER}

CORE = {
    "G0 admission and the path and policy rules": [SRC / "g0.py", SRC / "policy.py"],
    "G1 driver": [SRC / "g1.py"],
    "G2 driver": [SRC / "g2.py"],
    "Gate cell driver (G1 and G2) and its in-cell runner": [SRC / "gatecell.py", ROOT / "shared" / "gate" / "gate_run.py"],
    "Hashing, results and the gate store": [SRC / "results.py", SRC / "store.py"],
    "Merge function and signed merge": [SRC / "merge.py"],
    "Remote hook": [ROOT / "adapters" / "remote" / "local_bare" / "pre_receive.py"],
    "Plumbing: hardened git and the pipeline": [SRC / "gitutil.py", SRC / "pipeline.py"],
}
ADAPTERS = {
    "Static analysis interface and ruff+mypy adapter": [ROOT / "adapters" / "static_analysis" / "interface.py",
                                                       ROOT / "adapters" / "static_analysis" / "python_ruff_mypy" / "adapter.py"],
    "Remote interface and local bare adapter": [ROOT / "adapters" / "remote" / "interface.py",
                                               ROOT / "adapters" / "remote" / "local_bare" / "adapter.py"],
}
NOT_CORE = {
    "Fixtures and session helpers (tests only)": [SRC / "fixture.py", SRC / "session.py"],
    "Scripted agents of the corpus and of the test user (in the cell)": [ROOT / "shared" / "stub_agent" / "gate_attacks.py",
                                                                      ROOT / "shared" / "stub_agent" / "code_under_test.py"],
    "Tests": sorted((P14 / "tests").glob("*.py")),
}
TOOL_LOCKS = ("package-lock.json", "package.json")  # the tool environments' locks (0044): generated, not policy
POLICY = [P14 / "gate-store" / name for name in ("policy.json", "repositories.json")] + sorted(f for f in (P14 / "gate-store" / "tools").rglob("*")
                                                                                              if f.is_file() and f.suffix != ".lock" and f.name not in TOOL_LOCKS)


def count(path: Path) -> tuple[int, int]:
    """(physical lines, code lines) of a file."""
    text = path.read_text()
    physical = len(text.splitlines())
    if path.suffix != ".py":
        return physical, sum(1 for line in text.splitlines() if line.strip())
    docstrings: set[int] = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(node, clean=False):
            first = node.body[0]
            docstrings.update(range(first.lineno, first.end_lineno + 1))
    lines = set()
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type not in IGNORED_TOKENS:
            lines.update(range(token.start[0], token.end[0] + 1))
    return physical, len(lines - docstrings)


def group_totals(groups: dict[str, list[Path]]) -> dict[str, dict]:
    out = {}
    for name, files in groups.items():
        per_file = {str(f.relative_to(ROOT)): count(f) for f in files}
        out[name] = {"files": {k: {"lines": a, "code_lines": b} for k, (a, b) in per_file.items()},
                     "lines": sum(a for a, _ in per_file.values()), "code_lines": sum(b for _, b in per_file.values())}
    return out


def shared_changes(base: str = "origin/main") -> dict:
    """Lines P14 added to or changed in shared/, adapters/sandbox and host/ (the factory test command's plumbing)."""
    stat = subprocess.run(["git", "diff", "--numstat", base, "--", "shared", "adapters/sandbox", "host"], cwd=ROOT,
                          capture_output=True, text=True).stdout
    files = {}
    for line in stat.splitlines():
        added, deleted, name = line.split("\t")
        files[name] = {"added": int(added), "deleted": int(deleted)}
    return {"files": files, "added": sum(f["added"] for f in files.values()), "deleted": sum(f["deleted"] for f in files.values())}


def report() -> dict:
    core, adapters, other = group_totals(CORE), group_totals(ADAPTERS), group_totals(NOT_CORE)
    named = ("G0 admission and the path and policy rules", "G1 driver", "G2 driver", "Hashing, results and the gate store",
             "Merge function and signed merge", "Remote hook")
    return {"core": core, "adapters": adapters, "not_core": other,
            "core_total": {"lines": sum(g["lines"] for g in core.values()), "code_lines": sum(g["code_lines"] for g in core.values())},
            "briefed_parts_total": {"lines": sum(core[n]["lines"] for n in named),
                                    "code_lines": sum(core[n]["code_lines"] for n in named)},
            "policy_and_tool_config": {str(f.relative_to(ROOT)): count(f)[0] for f in POLICY},
            "shared_changes": shared_changes()}


def main() -> int:
    data = report()
    print(json.dumps(data, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
