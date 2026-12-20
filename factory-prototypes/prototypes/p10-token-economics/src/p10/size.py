"""Core size: Z1 lines for fetch control, counting and scoring, apart from tests and adapters."""

from __future__ import annotations

import json

from p10.state import PROTOTYPE_DIR

SRC = PROTOTYPE_DIR / "src" / "p10"
CORE = {
    "fetch control": ("fetchpolicy.py", "fetch.py"),
    "counting": ("counting.py",),
    "scoring": ("grading.py", "sections.py", "verbatim.py", "stats.py", "cost.py"),
}
OTHER_Z1 = ("catalogue.py", "corpus.py", "transforms.py", "pipeline.py", "client.py", "budget.py",
            "gateway_session.py", "reader.py", "questions.py", "answers.py", "judge.py", "metered.py", "run.py",
            "measure.py", "project.py", "fixtures.py", "store.py", "state.py", "report.py", "size.py")


def code_lines(name: str) -> int:
    lines = 0
    in_doc = False
    for line in (SRC / name).read_text().splitlines():
        s = line.strip()
        if s.startswith(('"""', "'''")):
            closes = s.count('"""') + s.count("'''") >= 2 and len(s) > 3
            in_doc = not in_doc and not closes
            continue
        if in_doc or not s or s.startswith("#"):
            continue
        lines += 1
    return lines


def sizes() -> dict:
    core = {part: {name: code_lines(name) for name in names} for part, names in CORE.items()}
    other = {name: code_lines(name) for name in OTHER_Z1 if (SRC / name).exists()}
    return {"core": core, "core_total": sum(sum(v.values()) for v in core.values()),
            "other_z1": other, "other_z1_total": sum(other.values())}


if __name__ == "__main__":
    print(json.dumps(sizes(), indent=1))
