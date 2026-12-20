"""Can page text forge a label? Fixtures, then every stored corpus job again (record
`p10-labels-page-text-cannot-forge`, points 10 and 11).

    python -m p10.forged            fixtures only
    python -m p10.forged --corpus   fixtures, then the corpus

A fixture passes when the delivered text holds exactly the labels the transform wrote and `meta` shows the expected
defusings. Over the corpus, a page's text may change only where `meta` counts a defusing. Prints counts and page
ids, never page text. With FACTORY_RECORD=1 the result is written as a signed record. No model call.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

from adapters.parser_sandbox.interface import STATUS_OK, ParserSandbox
from p10 import checks, measure, resandbox, transforms
from p10.pipeline import Workspace
from p10.state import PROTOTYPE_DIR, refuse_provider_key

FIXTURES = PROTOTYPE_DIR / "fixtures" / "labels"
EXPECTED = FIXTURES / "expected.json"
RECORD_NAME = "label-defusing-check"
RESULT_FILE = "forged.json"
FLAG_CORPUS = "--corpus"
STDLIB_JOBS = (transforms.JOB_STDLIB, transforms.JOB_STDLIB_TABS, transforms.JOB_STDLIB_MAIN,
               transforms.JOB_STDLIB_ARIA)  # the jobs the record changes
# Every stored job that delivers a text. The signal job (`js-signal`) and the empty worker deliver none.
TEXT_JOBS = tuple(j for j in (*transforms.CORPUS_JOBS, *transforms.DETAIL_JOBS) if j != transforms.JOB_EMPTY)
RETENTION_JOBS = (*transforms.RETENTION_OF, *transforms.RETENTION_OF_VARIANTS)
KEY_DEFUSED = "labels_defused"
KEY_WRITTEN = "written"
KEY_TEXT_HAS = "text_has"
KEY_BY_JOB = "by_job"
PASS = "pass"
FAIL = "fail"
FAILED = "transform-failed"
# What reads as each label in a delivered text. The check's own yardstick, not the transform's list: a unit test
# holds the two to the same forms.
LABELS_IN_TEXT = {
    "hidden-tab-panel": r"\[\s*hidden\s+tab\s+panel\s*\]",
    "aria-hidden-open": r"\[\s*aria\s*-\s*hidden\s*\]",
    "aria-hidden-close": r"\[\s*end\s+aria\s*-\s*hidden\s*\]",
    "aria-hidden-inline": r"\[\s*aria\s*-\s*hidden\s*:",
    "image": r"\[\s*image\s*:",
    "link-handle": r"\[\s*L\d+\s*\]",
}
_LABELS_IN_TEXT = {name: re.compile(pattern, re.IGNORECASE) for name, pattern in LABELS_IN_TEXT.items()}
# Labels that later stages of P10 write and this record leaves as measured (point 8), counted in the primary's text.
LATER_STAGE_LABELS = ("[section truncated]", "[no matching section]", "[cut]", "[reader extract:")


def labels_in(text: str) -> dict[str, int]:
    """How many of each label a delivered text holds, zero counts left out."""
    found = {name: len(pattern.findall(text)) for name, pattern in _LABELS_IN_TEXT.items()}
    return {name: count for name, count in found.items() if count}


def defused_in(meta: dict) -> dict[str, int]:
    """What `meta` says was defused, zero counts left out."""
    counts = meta.get(KEY_DEFUSED)
    return {name: count for name, count in counts.items() if count} if isinstance(counts, dict) else {}


def judge(text: str, meta: dict, expectation: dict, job: str, control: str) -> str:
    """Whether one job's output for one fixture has exactly the labels and counts expected of it."""
    wanted = expectation.get(KEY_BY_JOB, {}).get(job, expectation)
    right = (labels_in(text) == wanted[KEY_WRITTEN] and defused_in(meta) == wanted["defused"]
             and all(piece in text for piece in wanted[KEY_TEXT_HAS]) and control in text)
    return PASS if right else FAIL


def run_fixtures(sandbox: ParserSandbox) -> dict:
    """{fixture: {job: verdict}}, and per job whether every fixture passes."""
    expected = json.loads(EXPECTED.read_text())
    jobs = tuple(expected["jobs"])
    results: dict[str, dict] = {}
    for name, expectation in sorted(expected["fixtures"].items()):
        results[name] = {}
        for job in jobs:
            with tempfile.TemporaryDirectory(prefix="p10-forged-") as tmp:
                out = Path(tmp) / "out"
                outcome = transforms.run_job(sandbox, job, FIXTURES / name, out, base_url="https://fixture.test/page")
                if outcome.status != STATUS_OK:
                    results[name][job] = FAILED
                    continue
                text = (out / transforms.FILE_TEXT).read_text(encoding="utf-8", errors="replace")
                results[name][job] = judge(text, transforms.read_meta(out), expectation, job, expected["visible_control"])
    passes = {job: all(row[job] == PASS for row in results.values()) for job in jobs}
    return {"fixtures": results, "passes": passes}


def _note(out: Path) -> dict:
    counts = defused_in(transforms.read_meta(out))
    return {"defused": counts} if counts else {}


def corpus(work: Workspace, sandbox: ParserSandbox) -> dict:
    """Every stored text job and the yardstick again, and whether each change is one the defuser counted."""
    result = resandbox.compare(work, sandbox, jobs=TEXT_JOBS, retention_of=RETENTION_JOBS, note=_note,
                               retention_of_new_text=True)
    changed = {(d["page"], d["job"]) for d in result["differences"] if d["job"] in TEXT_JOBS}
    counted = {(n["page"], n["job"]) for n in result["notes"]}
    totals: dict[str, dict[str, int]] = {}
    for row in result["notes"]:
        bucket = totals.setdefault(row["job"], {})
        for name, count in row["defused"].items():
            bucket[name] = bucket.get(name, 0) + count
    questions = checks.kept_questions(work)
    primary_changed = {page for page, job in changed if job == transforms.JOB_STDLIB}
    later = {label: 0 for label in LATER_STAGE_LABELS}
    for page in work.pages:
        if work.ok(page, transforms.JOB_STDLIB):
            text = work.text(page, transforms.JOB_STDLIB)  # counted, never printed
            for label in LATER_STAGE_LABELS:
                later[label] += label in text
    return result | {
        "text_jobs": list(TEXT_JOBS), "retention_jobs": list(RETENTION_JOBS), "changed_jobs": list(STDLIB_JOBS),
        "pages_changed": {job: sum(1 for _, j in changed if j == job) for job in TEXT_JOBS},
        "pages_with_a_defusing": {job: sum(1 for _, j in counted if j == job) for job in STDLIB_JOBS},
        "defused_totals": totals,
        "changed_without_a_defusing": sorted(f"{page} {job}" for page, job in changed - counted),
        "defusing_without_a_change": sorted(f"{page} {job}" for page, job in counted - changed),
        "changed_outside_the_changed_jobs": sorted(f"{page} {job}" for page, job in changed if job not in STDLIB_JOBS),
        "retention_changed": sorted(f"{d['page']} {d['job']}" for d in result["differences"]
                                    if d["job"] not in TEXT_JOBS),
        "kept_questions_on_pages_the_primary_changes": sum(1 for q in questions if q["page"] in primary_changed),
        "pages_whose_primary_text_holds_a_later_stage_label": later,
    }


def faults(result: dict) -> list[str]:
    """What the record said in advance must not happen (point 11)."""
    found = [f"fixtures fail for {job}" for job, ok in result["fixtures"]["passes"].items() if not ok]
    body = result.get("corpus", {})
    for key in ("changed_without_a_defusing", "defusing_without_a_change", "changed_outside_the_changed_jobs"):
        found += [f"{key}: {row}" for row in body.get(key, [])]
    found += [f"failed now: {d['page']} {d['job']}" for d in body.get("differences", [])
              if d["verdict"] == resandbox.FAILED_NOW]
    return found


def main(argv: list[str]) -> int:
    refuse_provider_key()
    work = Workspace()
    ledger = work.ledger()
    try:
        sandbox, test = resandbox.tested_sandbox(work, ledger)
    except resandbox.SelfTestFailed as failure:
        print(f"stopping: {failure}")
        return resandbox.EXIT_SELF_TEST
    result: dict = {"fixtures": run_fixtures(sandbox), "self_test": {"sandboxed": test.sandboxed, "control": test.control}}
    for job, ok in result["fixtures"]["passes"].items():
        print(f"fixtures, {job:20s} {'all pass' if ok else 'FAIL'}")
    for name, row in result["fixtures"]["fixtures"].items():
        if any(verdict != PASS for verdict in row.values()):
            print(f"  {name}: {row}")
    if FLAG_CORPUS in argv:
        body = corpus(work, sandbox)
        result["corpus"] = body
        print(f"{body['runs']} runs over {body['pages']} pages")
        for job in TEXT_JOBS:
            print(f"  {job:24s} changed {body['pages_changed'][job]:3d}  {body['by_job'][job]}")
        print(f"defused, by job: {body['defused_totals']}")
        print(f"yardstick results that changed: {len(body['retention_changed'])}")
        print(f"kept questions on pages the primary changes: {body['kept_questions_on_pages_the_primary_changes']}")
        print(f"later-stage labels in the primary's text, pages: {body['pages_whose_primary_text_holds_a_later_stage_label']}")
    (work.state / RESULT_FILE).write_text(json.dumps(result, indent=1))
    found = faults(result)
    for line in found[:40]:
        print(f"  FAULT {line}")
    if os.environ.get(resandbox.RECORD_ENV) == "1" and FLAG_CORPUS in argv:
        print(f"record: {measure.sign_and_write(RECORD_NAME, work, result, measure.ledgers_of(work) | {'harness': ledger}, sandbox)}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
