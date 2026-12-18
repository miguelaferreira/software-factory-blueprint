"""The frozen corpus: bytes by hash outside git, a committed manifest, and seeded draws for every subset (record
`p10-source-catalogue-and-frozen-corpus`)."""

from __future__ import annotations

import hashlib
import json
import os
import random
from pathlib import Path

from factory import events as ev
from p10 import catalogue
from p10.state import PROTOTYPE_DIR, p10_state

MANIFEST = PROTOTYPE_DIR / "catalogue" / "manifest.json"
QUESTION_PAGES = 100
RAW_PAGES = 30
REPEAT_PAGES = 17
PILOT_PAGES = 10
MIN_PER_CLASS_QUESTIONS = 8
MIN_PER_CLASS_RAW = 3
PURPOSE_QUESTIONS = "questions"
PURPOSE_RAW = "raw"
PURPOSE_REPEATS = "repeats"
PURPOSE_PILOT = "pilot"


def objects_dir() -> Path:
    path = p10_state() / "corpus" / "objects"
    path.mkdir(parents=True, exist_ok=True)
    return path


def object_path(sha256: str) -> Path:
    return objects_dir() / sha256


def load_manifest(path: Path | None = None) -> dict:
    path = path or MANIFEST  # looked up at call time, so a test can point it elsewhere
    if not Path(path).exists():
        return {"sources_sha256": "", "rows": []}
    return json.loads(Path(path).read_text())


def save_manifest(manifest: dict, path: Path | None = None) -> None:
    path = path or MANIFEST
    tmp = Path(f"{path}.tmp")
    tmp.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    os.replace(tmp, path)


def manifest_hash(path: Path | None = None) -> str:
    path = path or MANIFEST
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).exists() else ""


def fetched(manifest: dict) -> list[dict]:
    """Rows whose bytes are in the store, in manifest order."""
    return [row for row in manifest["rows"] if row["outcome"] == ev.FETCH_FETCHED and object_path(row["sha256"]).exists()]


def draw(rows: list[dict], total: int, minimum: int, seed: str, purpose: str) -> list[dict]:
    """A seeded, per-class draw: proportional to class sizes, at least `minimum` per class where a class has them.
    Nobody picks pages after seeing them: the seed is the corpus manifest hash plus the purpose."""
    rng = random.Random(f"{seed}:{purpose}")
    by_class: dict[str, list[dict]] = {c: [] for c in catalogue.CLASSES}
    for row in sorted(rows, key=lambda r: r["id"]):
        by_class.setdefault(row["class"], []).append(row)
    for members in by_class.values():
        rng.shuffle(members)
    total = min(total, len(rows))
    quota = {c: min(len(m), minimum) for c, m in by_class.items()}
    # Hand out what is left one at a time to the class furthest below its proportional share.
    while sum(quota.values()) < total:
        candidates = [c for c, m in by_class.items() if quota[c] < len(m)]
        if not candidates:
            break
        best = max(candidates, key=lambda c: (len(by_class[c]) / max(len(rows), 1)) * total - quota[c])
        quota[best] += 1
    while sum(quota.values()) > total:  # the minimums alone can exceed a small total
        best = max((c for c in quota if quota[c] > 0), key=lambda c: quota[c])
        quota[best] -= 1
    chosen = [row for c in catalogue.CLASSES for row in by_class.get(c, [])[:quota.get(c, 0)]]
    return sorted(chosen, key=lambda r: r["id"])


def subsets(usable: list[dict], seed: str) -> dict[str, list[str]]:
    """Ids for each subset. Raw, repeats and pilot are drawn from the question pages."""
    questions = draw(usable, QUESTION_PAGES, MIN_PER_CLASS_QUESTIONS, seed, PURPOSE_QUESTIONS)
    raw = draw(questions, RAW_PAGES, MIN_PER_CLASS_RAW, seed, PURPOSE_RAW)
    repeats = draw(questions, REPEAT_PAGES, 2, seed, PURPOSE_REPEATS)
    # The pilot must price every step, so it takes 4 raw pages and 6 others.
    raw_ids = {r["id"] for r in raw}
    pilot = draw(raw, 4, 0, seed, PURPOSE_PILOT) + draw([q for q in questions if q["id"] not in raw_ids],
                                                        PILOT_PAGES - 4, 0, seed, PURPOSE_PILOT)
    ids = lambda rows: sorted(r["id"] for r in rows)  # noqa: E731
    return {PURPOSE_QUESTIONS: ids(questions), PURPOSE_RAW: ids(raw), PURPOSE_REPEATS: ids(repeats),
            PURPOSE_PILOT: ids(pilot)}
