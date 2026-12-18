#!/usr/bin/env python3
"""Operator step: approve the P10 source list before anything is fetched.

    scripts/approve_sources.py             # dry run: prints the list by class and host, changes nothing
    scripts/approve_sources.py --approve   # signs the list's hash with the operator key

The fetcher refuses to run unless this approval matches the list as it is. Editing the list afterwards makes the
approval stale. The build session does not run this script.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "shared"), str(HERE.parent / "src")]

from factory.manifest import OperatorKey  # noqa: E402
from p10 import catalogue  # noqa: E402
from p10.state import factory_state  # noqa: E402


def main(argv: list[str]) -> int:
    sources = catalogue.load()
    by_class: dict[str, list] = {}
    for s in sources:
        by_class.setdefault(s.source_class, []).append(s)
    for name in catalogue.CLASSES:
        members = by_class.get(name, [])
        print(f"\n== {name}: {len(members)} listed (wanted {catalogue.TARGETS[name]}) ==")
        for s in sorted(members, key=lambda s: (s.host, s.url)):
            flags = " ".join(x for x in (s.subclass, s.generator, "tabs" if s.tabs else "") if x)
            print(f"  {s.url}   [{flags}]")
    hosts = sorted(catalogue.hosts(sources))
    digest = catalogue.sources_hash()
    print(f"\n{len(sources)} URLs on {len(hosts)} hosts. A redirect may only land on one of these hosts:")
    print("  " + ", ".join(hosts))
    print(f"\nsha256 of sources.json: {digest}")
    if "--approve" not in argv:
        print("dry run: nothing signed. Read the list, then run again with --approve.")
        return 0
    key = OperatorKey(factory_state() / "keys").ensure()
    record = {"sources_sha256": digest, "approved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "urls": len(sources), "operator_key": key.fingerprint(),
              "signature": catalogue.sign_hash(digest, key.private)}
    catalogue.APPROVAL.write_text(json.dumps(record, indent=1) + "\n")
    print(f"approved: {catalogue.APPROVAL} ({catalogue.approval_status(key.public.read_text())})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
