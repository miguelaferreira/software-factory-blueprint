"""Lines of P15's core (collection, tripwires, G3, environments), apart from tests and adapters, and where it grew."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
CORE = {
    "collection (p15/collect.py)": "prototypes/p15-test-integrity/src/p15/collect.py",
    "tripwires (p15/tripwire.py)": "prototypes/p15-test-integrity/src/p15/tripwire.py",
    "base run (p15/baseline.py)": "prototypes/p15-test-integrity/src/p15/baseline.py",
    "G3 (p15/g3.py)": "prototypes/p15-test-integrity/src/p15/g3.py",
    "environments (p15/envs.py)": "prototypes/p15-test-integrity/src/p15/envs.py",
    "suite + ecosystems": "prototypes/p15-test-integrity/src/p15/suite.py",
    "in-cell runner (shared/gate/gate_run.py)": "shared/gate/gate_run.py",
    "env builder (shared/gate/env_build.py)": "shared/gate/env_build.py",
    "harnesses (shared/gate/harness/)": "shared/gate/harness",
}
ADAPTERS = ["adapters/test_runner", "adapters/mutation", "adapters/environment",
            "adapters/static_analysis/typescript_tsc_biome"]


def code_lines(path: Path) -> int:
    n = 0
    for f in ([path] if path.is_file() else sorted(path.rglob("*"))):
        if f.is_file() and f.suffix in (".py", ".mjs") and "__pycache__" not in f.parts:
            for line in f.read_text().splitlines():
                s = line.strip()
                if s and not s.startswith("#") and not s.startswith("//"):
                    n += 1
    return n


def main() -> None:
    core = {name: code_lines(ROOT / rel) for name, rel in CORE.items()}
    adapters = {rel: code_lines(ROOT / rel) for rel in ADAPTERS}
    print(json.dumps({"core": core, "core_total": sum(core.values()),
                      "adapters": adapters, "adapters_total": sum(adapters.values())}, indent=1))


if __name__ == "__main__":
    main()
