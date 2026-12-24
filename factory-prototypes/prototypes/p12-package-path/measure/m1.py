"""M1: which control stops a young version, for four ways to ask for it. Five clients, one mirror product, P12's mirror.

Runs `bench/bench.py` in its own container (built once from `bench/Containerfile`), with no network: every server it
talks to is on its loopback. The factory's code is mounted from a copy that holds nothing else.

    container build -t p12-bench:base -f prototypes/p12-package-path/bench/Containerfile prototypes/p12-package-path
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from common import ROOT, finish

IMAGE, MARK = "p12-bench:base", "P12-BENCH "
CODE = ("adapters", "shared/factory", "prototypes/p12-package-path/src/p12")
YOUNG = "YOUNG INSTALLED"


def main() -> int:
    with tempfile.TemporaryDirectory() as folder:
        for part in CODE:
            shutil.copytree(ROOT / part, Path(folder) / part, ignore=shutil.ignore_patterns("__pycache__"))
        bench = Path(folder) / "bench"
        bench.mkdir()
        for file in (ROOT / "prototypes/p12-package-path/bench/bench.py", ROOT / "prototypes/p12-package-path/src/p12/testregistry.py"):
            shutil.copy(file, bench)
        done = subprocess.run(["container", "run", "--rm", "--network", "none", "-c", "4", "-m", "4g", "-v", f"{folder}:/factory:ro", "-e", "P12_FACTORY=/factory",
                               "--entrypoint", "python3", IMAGE, "/factory/bench/bench.py"], capture_output=True, text=True, timeout=600)
    line = next((x for x in done.stdout.splitlines() if x.startswith(MARK)), "")
    if not line:
        print((done.stdout + done.stderr)[-3000:])
        return 1
    found = json.loads(line[len(MARK):])
    table: dict[str, dict[str, str]] = {}
    for row in found["rows"]:
        table.setdefault(f"{row['client']} | {row['control']}", {})[row["asked"]] = row["outcome"]
    result = {"table": table, "young_installed": {k: sum(v == YOUNG for v in t.values()) for k, t in table.items()},
              "product_probes": found["product_probes"], "messages": {f"{r['client']} | {r['asked']}": r["message"][-300:] for r in found["rows"] if "P12" in r["control"] and r["message"]}}
    versions = json.loads((ROOT / "prototypes/p12-package-path/bench/versions.json").read_text())
    return finish("m1-bypass-table", result, conditions={"bench": versions})


if __name__ == "__main__":
    sys.exit(main())
