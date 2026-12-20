"""`make p10`: everything that needs no model spend.

    python -m p10.run

The sandbox self-test, the hidden-channel fixtures, every transform over the frozen corpus, the retention yardstick,
the choice of the primary inert transform, and token counts where the gateway is up (counting is free). It prints
counts and writes results under the state folder; with FACTORY_RECORD=1 it also writes the signed measurement records
it can (M1's page levels, M2, M6, core size). It never prints page text.
"""

from __future__ import annotations

import json
import os
import sys
import time

from adapters.parser_sandbox.macos_sandbox_exec.adapter import MacosSandboxExec
from factory import events as ev
from p10 import fixtures, measure, transforms
from p10.client import GatewayClient
from p10.counting import TokenCounter
from p10.pipeline import USEFUL, Workspace, choose_primary
from p10.state import refuse_provider_key

RUN = "p10"
RECORD_ENV = "FACTORY_RECORD"
EXIT_SANDBOX = 3
RESULTS_FILE = measure.MODEL_FREE_FILE


def main() -> int:
    refuse_provider_key()
    work = Workspace()
    ledger = work.ledger()
    sandbox = MacosSandboxExec()

    test = sandbox.self_test(work.state / "sandbox-canary")
    ledger.append(run=RUN, source=ev.SOURCE_P10, kind=ev.KIND_SANDBOX_SELF_TEST, passed=test.passed,
                  sandboxed=test.sandboxed, control=test.control, sandbox=sandbox.name, version=sandbox.version)
    print(f"sandbox self-test ({sandbox.version}): {'passed' if test.passed else 'FAILED'} {test.sandboxed}")
    if not test.passed:
        print(f"stopping: {test.detail}. Nothing is transformed without the sandbox.")
        return EXIT_SANDBOX

    fixture_results = fixtures.run(sandbox)
    print("hidden-channel fixtures:")
    for name, row in fixture_results["fixtures"].items():
        cells = "  ".join(f"{job}={row[job]}" for job in fixtures.JOBS)
        print(f"  {name:28s}{' (expected miss)' if row['expected_miss'] else ''} {cells}")
    print(f"  passes every fixture: {fixture_results['passes']}")

    started = time.monotonic()
    ran = 0
    for index, page in enumerate(work.pages, 1):
        for job in (*transforms.CORPUS_JOBS, *transforms.SIGNAL_JOBS, *transforms.DETAIL_JOBS):
            if work.outcome(page, job).status == transforms.STATUS_NOT_RUN:
                outcome = transforms.transform_page(sandbox, job, page.row, page.source)
                ran += 1
                ledger.append(run=RUN, source=ev.SOURCE_P10, kind=ev.KIND_TRANSFORM_RESULT, page=page.id, job=job,
                              status=outcome.status, cpu_seconds=outcome.cpu_seconds,
                              max_rss_bytes=outcome.max_rss_bytes)
        for job in (*transforms.RETENTION_OF, *transforms.RETENTION_OF_VARIANTS):
            if work.ok(page, job):
                transforms.retention_for(sandbox, job, page.row, page.source)
        if index % 25 == 0:
            print(f"  transformed {index}/{len(work.pages)} pages")
    print(f"corpus: {len(work.pages)} pages, {ran} transform runs in {time.monotonic() - started:.1f}s")

    kept = measure.retention_shares(work)
    if work.pages and not work.primary:
        primary, reason = choose_primary(fixture_results["passes"], kept)
        if not primary:
            print(f"stopping: {reason}")
            return EXIT_SANDBOX
        work.primary_path().write_text(json.dumps({"primary": primary, "reason": reason, "manifest": work.seed,
                                                   "epochs": transforms.EPOCHS,
                                                   "kept_share": kept,
                                                   "fixture_passes": fixture_results["passes"]}, indent=1))
        work.__dict__.pop("primary", None)
        print(f"primary inert transform: {primary} ({reason})")
    elif work.pages:
        print(f"primary inert transform: {work.primary} (fixed earlier for this corpus)")

    client = GatewayClient(ledger, soft_stop=None)
    up = client.reachable()
    counter = TokenCounter(client if up else None, work.state / "cache" / "tokens.jsonl", ledger)
    if up:
        measure.count_levels(work, counter)
        print(f"token counting: {counter.requests} requests, {counter.hits} cache hits")
    else:
        print("token counting: the gateway is not running, so only cached counts are used (no estimate is "
              "substituted). Start it with scripts/start_gateway.sh; counting is free.")

    results = {"fixtures": fixture_results, "sandbox": {"name": sandbox.name, "version": sandbox.version,
                                                        "self_test": test.sandboxed},
               "usefulness": {job: measure.usefulness_counts(work, job) for job in transforms.INERT_CANDIDATES}}
    (work.state / RESULTS_FILE).write_text(json.dumps(results, indent=1))
    for job, counts in results["usefulness"].items():
        print(f"M2 {job}: {counts['total']}")
    if work.pages:
        useful = sum(1 for p in work.pages if work.primary and work.usefulness(p, work.primary) == USEFUL)
        print(f"usable pages for questions: {useful} of {len(work.pages)}")
    if os.environ.get(RECORD_ENV) == "1":
        for path in measure.write_model_free(work, counter, fixture_results, sandbox, ledger):
            print(f"record: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
