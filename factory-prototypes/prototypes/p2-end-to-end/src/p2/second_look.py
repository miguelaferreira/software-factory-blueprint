"""Was refused work wrong, and are accepted tests right? A free check after the runs, no model call.

The gates cannot answer either question about themselves. Tests are run against the reference solution of the task after
them: a test that fails there asks for something the reference, which passes every held-out example, does not do. Refused
builds get the held-out examples that accepted builds already had. `python -m p2.second_look apple-container`.
"""

from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor

from factory import task_types as types
from p2 import experiment as ex, heldout, repos, report, specs, workers as w
from p2.bench import Bench
from p2.session import runtime_named
from p2.stats import accepted, by

AT_ONCE = 4
NAME = "second-look"
RIGHT, WRONG, REFUSED = "right", "wrong", "refused"
TESTS = "tests/"


def new_tests(before: dict[str, bytes], after: dict[str, bytes]) -> dict[str, bytes]:
    """The test files a change adds or edits, whole."""
    return {name: data for name, data in after.items() if name.startswith(TESTS) and before.get(name) != data}


def to_run(row: dict, patch: bytes) -> tuple[dict[str, bytes], dict[str, bytes]]:
    """The tree and the test files that say whether this change was right."""
    task = next(t for t in specs.all_tasks() if t.id == row["task"])
    base = specs.prepared(task)
    if task.type != types.TEST_WRITER:
        return repos.patched(base, [patch]), specs.load(task.spec).held_out()
    build = next(t for t in specs.all_tasks() if t.tests_from == task.id)
    return repos.patched(base, [build.reference()]), new_tests(base, repos.patched(base, [patch]))


def wanted(rows: list[dict]) -> list[dict]:
    """Every try that wrote tests, and the builds that were refused."""
    return [r for r in rows if r["outcome"] in (w.ACCEPTED, w.MERGED, w.REJECTED)
            and (r["type"] == types.TEST_WRITER or (r["type"] in report.BUILDS and not accepted(r)))]


def summary(looked: list[dict]) -> dict:
    return {"/".join(key): {"tries": len(group), RIGHT: sum(not r["failed"] for r in group), WRONG: sum(bool(r["failed"]) for r in group)}
            for key, group in sorted(by(looked, "part", "type", "tier", "verdict").items())}


def look(bench: Bench, rows: list[dict]) -> list[dict]:
    envs = {name: bench.remote(f"{NAME}-{name}", repos.repository(name).files)[0] for name in (repos.MARKDOWN, repos.NOTES)}

    def one(row: dict) -> dict:
        files, tests = to_run(row, ex.patch_of(row))
        answers = heldout.run(envs[row["repository"]], row["repository"], files, tests)
        return {k: row[k] for k in ("try", "part", "task", "type", "tier")} | {
            "verdict": w.ACCEPTED if accepted(row) else REFUSED, "codes": sorted({f["code"] for f in row["findings"]}),
            "refused_tests": sorted({f["location"] for f in row["findings"]}), "ran": len(answers.passed) + len(answers.failed), "failed": list(answers.failed)}
    with ThreadPoolExecutor(AT_ONCE) as pool:
        return list(pool.map(one, rows))


def main(runtime: str) -> int:
    looked = look(Bench.open(runtime_named(runtime), NAME), wanted(ex.rows(ex.PILOT) + ex.rows(ex.RUN)))
    for row in looked:
        print(row["try"], row["verdict"], row["codes"], f"{row['ran'] - len(row['failed'])}/{row['ran']}", row["failed"], flush=True)
    print(summary(looked))
    report.record_if_asked({NAME: {"summary": summary(looked), "each": looked}}, runtime)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
