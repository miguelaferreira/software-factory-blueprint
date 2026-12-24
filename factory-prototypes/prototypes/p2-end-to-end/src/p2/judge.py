"""OPERATOR STEP: ten accepted changes, in random order, without the model's name: right, wrong, or can't tell (M9).

    python -m p2.judge      python -m p2.judge --dry-run
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

from factory import task_types as types
from p2 import experiment as ex, repos, specs, stats

MANY, SEED = 10, 9
RIGHT, WRONG, UNSURE = "right", "wrong", "can't tell"
ANSWERS = {"r": RIGHT, "w": WRONG, "c": UNSURE}
FILE = repos.STATE / "judgements.json"
JUDGED = (types.FEATURE, types.REFACTOR)  # changes to behaviour or structure: what a reader can call wrong


def drawn(rows: list[dict], many: int = MANY) -> list[dict]:
    """One accepted change per task before a second of any, and then in a drawn order."""
    draw = random.Random(SEED)
    groups = [g for _, g in sorted(stats.by((r for r in rows if stats.accepted(r) and r["type"] in JUDGED), "task").items())]
    for group in groups:
        draw.shuffle(group)
    draw.shuffle(groups)
    most = max(map(len, groups), default=0)
    chosen = [g[i] for i in range(most) for g in groups if i < len(g)][:many]
    draw.shuffle(chosen)
    return chosen


def shown(row: dict, patch: bytes, n: int, of: int) -> str:
    """What the operator sees: the clauses and the diff. Neither the model nor the run."""
    spec = specs.load(row["spec"])
    clauses = "\n".join(f"  {c['id']}. {c['text']}" + "".join(f"\n      Given: {e['given']}\n      Then:  {e['then']}" for e in c["examples"]) for c in spec.clauses)
    return f"{'=' * 100}\n{n} of {of}: {spec.title} ({row['step']}, {row['type']})\n{clauses}\n\n{patch.decode(errors='replace')}\n"


def run(rows: list[dict], root: Path, ask=input, path: Path = FILE) -> int:
    kept = json.loads(path.read_text()) if path.is_file() else []
    chosen, done = drawn(rows), {k["try"] for k in kept}
    for n, row in enumerate(chosen, 1):
        if row["try"] in done:
            continue
        print(shown(row, ex.patch_of(row, root), n, len(chosen)))
        started = time.time()
        while (answer := ask("Does it do what the clauses say? [r]ight, [w]rong, [c]an't tell: ").strip().lower()) not in ANSWERS:
            pass
        why = ask("In a few words, why? ").strip() if ANSWERS[answer] != RIGHT else ""
        kept.append({"try": row["try"], "answer": ANSWERS[answer], "why": why, "seconds": round(time.time() - started)})
        path.write_text(json.dumps(kept, indent=1))
    print(f"{len(kept)} judged. Next: make p2-report")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="p2-judge")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    rows = ex.rows(ex.RUN)
    if args.dry_run:
        print(f"dry run: {len(drawn(rows))} accepted changes would be shown. Nothing was asked.")
        return 0
    if not drawn(rows):
        print("no accepted change yet: make p2-run first")
        return 2
    return run(rows, ex.w.RUNS)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
