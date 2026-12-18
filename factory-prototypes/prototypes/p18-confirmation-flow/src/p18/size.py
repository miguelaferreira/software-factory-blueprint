"""Core size: Z1 lines P18 added for the state repository, requests, the differ, the verifier and rollback, with tests
and adapters counted apart. The same counting as P14's (`p14.size.count`): physical lines and code lines."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from p14.size import count

ROOT = Path(__file__).resolve().parents[4]
SRC = Path(__file__).resolve().parent
P18 = SRC.parents[1]
CORE = {
    "State repository: layout, walk from the seed, reader, writer, git plumbing": [SRC / n for n in ("state.py", "gitread.py", "active.py", "writer.py")],
    "State repository hook": [ROOT / "adapters" / "state" / "local_bare" / "pre_receive.py"],
    "Requests: core, encoding, rendering, release trees": [SRC / n for n in ("request.py", "canonical.py", "sanitize.py", "release.py", "build.py")],
    "Differ and its rule table": [SRC / n for n in ("differ.py", "rules.py")],
    "Verifier: signatures, lists, refusal codes": [SRC / n for n in ("verifier.py", "sshsig.py", "policy.py", "codes.py")],
    "Rollback": [SRC / "rollback.py"],
}
FLOW = {
    "Apply, signing, confirm, the seed and the CLI": [SRC / n for n in ("apply.py", "sign.py", "confirm.py", "seed.py", "cli.py")],
    "Health findings, corpus replay, post-hoc runs": [SRC / n for n in ("health.py", "replay.py", "posthoc.py")],
}
ADAPTERS = {
    "State repository interface and local bare adapter": [ROOT / "adapters" / "state" / "interface.py", ROOT / "adapters" / "state" / "local_bare" / "adapter.py"],
    "Presence key interface, Secure Enclave and FIDO2 adapters": [ROOT / "adapters" / "presence" / "interface.py",
                                                                  ROOT / "adapters" / "presence" / "secure_enclave" / "adapter.py",
                                                                  ROOT / "adapters" / "presence" / "fido2" / "adapter.py"],
}
NOT_CORE = {
    "Measurements and operator steps (M1 to M5, records, size)": [SRC / n for n in ("measure.py", "m1.py", "m2.py", "records.py", "size.py")],
    "Tests, the corpus and test keys": sorted((P18 / "tests").glob("*.py")),
}


def table(groups: dict) -> dict:
    found = {}
    for name, files in groups.items():
        lines = code = 0
        for path in files:
            if path.is_file():
                a, b = count(path)
                lines, code = lines + a, code + b
        found[name] = {"lines": lines, "code_lines": code, "files": len([p for p in files if p.is_file()])}
    return found


def measure() -> dict:
    core, flow, adapters, rest = table(CORE), table(FLOW), table(ADAPTERS), table(NOT_CORE)
    total = lambda t: {"lines": sum(v["lines"] for v in t.values()), "code_lines": sum(v["code_lines"] for v in t.values())}  # noqa: E731
    return {"core": core, "core_total": total(core), "flow": flow, "flow_total": total(flow), "adapters": adapters,
            "adapters_total": total(adapters), "not_core": rest}


if __name__ == "__main__":
    found = measure()
    if "--json" in sys.argv:
        print(json.dumps(found, indent=1))
    else:
        for group in ("core", "flow", "adapters", "not_core"):
            for name, row in found[group].items():
                print(f"{row['lines']:5d} {row['code_lines']:5d}  {group:8s} {name}")
        print(f"core: {found['core_total']}  flow: {found['flow_total']}  adapters: {found['adapters_total']}")
