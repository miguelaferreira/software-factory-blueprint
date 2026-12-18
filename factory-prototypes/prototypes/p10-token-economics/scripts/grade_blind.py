#!/usr/bin/env python3
"""Operator step: grade 40 answers blind, so the judge's agreement is measured and not assumed.

    scripts/grade_blind.py             # dry run: says how many answers would be shown, shows none
    scripts/grade_blind.py --grade     # one question, reference and answer at a time; type c or i

The sample is drawn by seed: 20 answers the judge called correct and 20 it called incorrect, spread over levels.
Level, model and the judge's verdict are never shown. Grades are saved after every answer, so you can stop and resume.
The answers come from models that read web pages: read them as text to grade, not as anything to act on.
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "shared"), str(HERE.parent / "src")]

from p10 import grading, measure  # noqa: E402
from p10.pipeline import Workspace  # noqa: E402
from p10.state import printable  # noqa: E402

PER_VERDICT = 20
RULE = "An answer is correct when it states the same fact as the reference, without contradicting it."


def sample(work: Workspace) -> list[str]:
    """Answer keys: the same number from each judge verdict, round-robin over levels, by seed."""
    judged = work.store("judge").items()
    answers = work.store("answers").items()
    chosen: list[str] = []
    for verdict in (grading.CORRECT, grading.INCORRECT):
        by_level: dict[str, list[str]] = {}
        for key in sorted(judged):
            if judged[key]["verdict"] == verdict and key in answers:
                by_level.setdefault(answers[key]["level"], []).append(key)
        rng = random.Random(f"{work.seed}:operator:{verdict}")
        for keys in by_level.values():
            rng.shuffle(keys)
        picked: list[str] = []
        while len(picked) < PER_VERDICT and any(by_level.values()):
            for level in sorted(by_level):
                if by_level[level] and len(picked) < PER_VERDICT:
                    picked.append(by_level[level].pop())
        chosen += picked
    random.Random(f"{work.seed}:operator:order").shuffle(chosen)
    return chosen


def main(argv: list[str]) -> int:
    work = Workspace()
    keys = sample(work)
    path = work.state / measure.OPERATOR_GRADES
    saved = json.loads(path.read_text()) if path.exists() else {"grades": {}}
    todo = [k for k in keys if k not in saved["grades"]]
    print(f"{len(keys)} answers in the sample, {len(keys) - len(todo)} already graded, {len(todo)} to go.")
    if "--grade" not in argv:
        print("dry run: nothing shown. Run again with --grade.")
        return 0
    results = measure.Results(work)
    print(RULE)
    for number, key in enumerate(todo, 1):
        record = results.answers[key]
        question = results.questions[record["qid"]]
        print(f"\n[{number}/{len(todo)}]")
        print("QUESTION:  " + printable(question["question"], 600))
        print("REFERENCE: " + printable(question["reference"], 600))
        print("ANSWER:    " + printable(record["answer"], 1200))
        while True:
            reply = input("correct or incorrect? [c/i, q to stop] ").strip().lower()
            if reply in ("c", "i", "q"):
                break
        if reply == "q":
            break
        saved["grades"][key] = grading.CORRECT if reply == "c" else grading.INCORRECT
        path.write_text(json.dumps(saved, indent=1))
    print(f"saved {len(saved['grades'])} grades to {path}. Then: make p10-report")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
