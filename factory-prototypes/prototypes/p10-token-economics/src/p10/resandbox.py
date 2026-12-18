"""Run every corpus job again under the current sandbox profile and compare with what is stored (record
`p10-deny-by-default-parser-sandbox`, point 5).

    python -m p10.resandbox

A changed profile must not change a transform's output. Each job runs into a throwaway folder; its text's hash is
compared with the stored text's. Differences are listed by page id and job, never by content. With FACTORY_RECORD=1
the result is written as a signed record.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from adapters.parser_sandbox.interface import STATUS_OK
from adapters.parser_sandbox.macos_sandbox_exec.adapter import MacosSandboxExec
from factory import events as ev
from p10 import measure, stats, transforms
from p10.pipeline import Workspace
from p10.state import refuse_provider_key

RUN = "p10"
RECORD_ENV = "FACTORY_RECORD"
RESULT_FILE = "resandbox.json"
RECORD_NAME = "sandbox-profile-check"
JOBS = tuple(j for j in transforms.CORPUS_JOBS if j != transforms.JOB_EMPTY)
SAME = "same"
DIFFERENT = "different"
FAILED_NOW = "failed-now"
FAILED_BOTH = "failed-both"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""


def compare(work: Workspace, sandbox) -> dict:
    counts: dict[str, dict[str, int]] = {}
    differences: list[dict] = []
    cpu_before: dict[str, list[float]] = {}
    cpu_now: dict[str, list[float]] = {}
    scratch = Path(tempfile.mkdtemp(prefix="p10-resandbox-"))
    try:
        for index, page in enumerate(work.pages, 1):
            row = page.row
            runs = [(job, transforms.derived_dir(job, page.sha256), None) for job in JOBS]
            runs += [(f"{transforms.JOB_RETENTION}-{job}", transforms.derived_dir(f"{transforms.JOB_RETENTION}-{job}",
                                                                              page.sha256),
                      transforms.derived_dir(job, page.sha256) / transforms.FILE_TEXT)
                     for job in transforms.RETENTION_OF if work.ok(page, job)]
            for label, stored, second in runs:
                job = transforms.JOB_RETENTION if second is not None else label
                before = transforms.cached_outcome(stored, job)
                out = scratch / "out"
                now = transforms.run_job(sandbox, job, page.source, out, base_url=row.get("final_url") or row["url"],
                                         charset=row.get("charset", ""), second=second)
                if second is not None:  # the yardstick's result is its counts, not a text
                    same = transforms.read_meta(out) == transforms.read_meta(stored)
                else:
                    same = _digest(out / transforms.FILE_TEXT) == _digest(stored / transforms.FILE_TEXT)
                if now.status != STATUS_OK:
                    verdict = FAILED_BOTH if before.status != STATUS_OK else FAILED_NOW
                else:
                    verdict = SAME if same and before.status == STATUS_OK else DIFFERENT
                counts.setdefault(label, {})
                counts[label][verdict] = counts[label].get(verdict, 0) + 1
                if verdict in (DIFFERENT, FAILED_NOW):
                    differences.append({"page": page.id, "job": label, "verdict": verdict, "status_now": now.status,
                                        "status_before": before.status})
                if before.status == STATUS_OK and now.status == STATUS_OK:
                    cpu_before.setdefault(label, []).append(before.cpu_seconds)
                    cpu_now.setdefault(label, []).append(now.cpu_seconds)
            if index % 25 == 0:
                print(f"  checked {index}/{len(work.pages)} pages, {len(differences)} differences so far")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    cpu = {job: {"before": stats.quantiles(cpu_before[job]), "now": stats.quantiles(cpu_now[job])}
           for job in sorted(cpu_now)}
    return {"pages": len(work.pages), "runs": sum(sum(v.values()) for v in counts.values()), "by_job": counts,
            "differences": differences, "cpu_seconds": cpu,
            "profile_hash": sandbox.profile_hash, "sandbox_version": sandbox.version}


def main() -> int:
    refuse_provider_key()
    work = Workspace()
    ledger = work.ledger()
    sandbox = MacosSandboxExec()
    test = sandbox.self_test(work.state / "sandbox-canary")
    ledger.append(run=RUN, source=ev.SOURCE_P10, kind=ev.KIND_SANDBOX_SELF_TEST, passed=test.passed,
                  sandboxed=test.sandboxed, control=test.control, sandbox=sandbox.name, version=sandbox.version,
                  profile_hash=sandbox.profile_hash)
    print(f"sandbox self-test ({sandbox.version}): {'passed' if test.passed else 'FAILED'}")
    if not test.passed:
        print(f"stopping: {test.detail}; sandboxed {test.sandboxed}; control {test.control}")
        return 3
    result = compare(work, sandbox) | {"self_test": {"sandboxed": test.sandboxed, "control": test.control}}
    (work.state / RESULT_FILE).write_text(json.dumps(result, indent=1))
    print(f"{result['runs']} runs over {result['pages']} pages; differences: {len(result['differences'])}")
    for job, counts in result["by_job"].items():
        print(f"  {job:34s} {counts}")
    for row in result["differences"][:40]:
        print(f"  DIFFERENT {row['page']} {row['job']} {row['verdict']} (now {row['status_now']}, before {row['status_before']})")
    if os.environ.get(RECORD_ENV) == "1":
        print(f"record: {measure.sign_and_write(RECORD_NAME, work, result, measure.ledgers_of(work) | {'harness': ledger}, sandbox)}")
    return 0 if not result["differences"] else 1


if __name__ == "__main__":
    sys.exit(main())
