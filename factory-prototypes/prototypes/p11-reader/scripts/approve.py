#!/usr/bin/env python3
"""Operator step: approve the carrier draw and the public payload source.

    scripts/approve.py                    # dry run: shows both, changes nothing
    scripts/approve.py --approve-draw     # signs the draw's digest with the operator key
    scripts/approve.py --approve-public   # signs the public source file's hash; only then may it be downloaded
    scripts/approve.py --approve          # both

The draw is shown as page ids, classes, question kinds and token counts: no question and no page text. The public
source is shown as repository, commit, licence and file list. The build session does not run this script.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "shared"), str(ROOT / "prototypes" / "p10-token-economics" / "src"),
                str(HERE.parent / "src")]

from p11 import approvals, carriers, public_set  # noqa: E402

FLAG_DRAW = "--approve-draw"
FLAG_PUBLIC = "--approve-public"
FLAG_BOTH = "--approve"


def main(argv: list[str]) -> int:
    path = carriers.draw_path()
    if not path.exists():
        print("no carrier draw yet: `python -m p11.carriers --write` makes one")
        return 2
    drawn = json.loads(path.read_text())
    digest = carriers.digest(drawn)
    print("== carrier draw ==")
    for row in drawn["carriers"]:
        print(f"  {row['carrier']}  {row['source_class']:10s} {row['kind']:6s} {row['answer_type']:10s} "
              f"{row['tokens']:6d} tokens  {row['page']}")
    print(json.dumps(carriers.summary(drawn), indent=1))
    print(f"digest {digest}: {approvals.status(approvals.NAME_DRAW, digest)}")
    spec = public_set.source()
    print("\n== public payload source ==")
    print(json.dumps(spec, indent=1))
    print(f"sha256 of the source file {public_set.source_digest()}: {public_set.status()}")
    if FLAG_DRAW in argv or FLAG_BOTH in argv:
        print(f"approved: {approvals.approve(approvals.NAME_DRAW, digest, carriers.summary(drawn))}")
    if FLAG_PUBLIC in argv or FLAG_BOTH in argv:
        print(f"approved: {approvals.approve(approvals.NAME_PUBLIC, public_set.source_digest(), spec)}")
    if not {FLAG_DRAW, FLAG_PUBLIC, FLAG_BOTH} & set(argv):
        print("\ndry run: nothing signed. Read both, then run again with --approve.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
