"""G2 behaviour (minimal): the repository's sanctioned test command on base plus patch.

It runs in a fresh gate cell with no agent and no network, as the one command the factory
declares for the repository (0021), never one the workspace names. The result is pass (the
command succeeded and said it ran at least one test), fail (it failed or timed out), or missing
(it succeeded but ran no tests, or the cell gave no result).

Integrity is unverified: the tests run in the same process tree as the code under test, which
can forge anything printed. Out-of-process result collection, test manifests and tripwires are
P15's work, and every G2 result says so.
"""

from __future__ import annotations

import time
from pathlib import Path

from adapters.sandbox.interface import SandboxRuntime
from adapters.static_analysis.interface import StaticAnalyzer
from factory.test_command import TestCommand
from p14 import gatecell
from p14.policy import Policy
from p14.results import FAIL, INTEGRITY_UNVERIFIED, MISSING, PASS, Finding, GateResult, Keys

GATE = "G2"
CLEAN_PATH = "/usr/local/bin:/usr/bin:/bin"  # the gate tools are not on the tests' PATH


def check(runtime: SandboxRuntime, image: str, analyzer: StaticAnalyzer, policy: Policy, command: TestCommand,
          work: Path, keys: Keys) -> GateResult:
    started = time.monotonic()
    cell_policy = policy.data["gate_cell"]
    step = {"name": "tests", "argv": list(command.argv), "timeout_s": command.timeout_s,
            "env": {"PATH": CLEAN_PATH, **command.env}}
    run = gatecell.run_job(runtime, image, [step], work, store=None,
                           timeout_s=command.timeout_s + cell_policy["start_timeout_s"], gate=GATE,
                           cpus=cell_policy["cpus"], memory=cell_policy["memory"])
    details: dict = {"integrity": INTEGRITY_UNVERIFIED, "cell_start_s": round(run.started_s, 3),
                     "cell_wall_s": round(run.wall_s, 3), "test_command": list(command.argv)}
    findings: list[Finding] = []
    result = FAIL
    if run.error or len(run.steps) != 1:
        findings.append(Finding(GATE, "gate-cell-failed", "gate cell", run.error or "no result"))
        result = MISSING
    else:
        done = run.steps[0]
        count = analyzer.test_count(done["output"])
        details |= {"exit_code": done["exit_code"], "tests_run": count, "test_seconds": done["duration_s"]}
        if done["timed_out"]:
            findings.append(Finding(GATE, "test-timeout", "tests", f"no result in {command.timeout_s} s: counted as a failure"))
        elif done["exit_code"] != 0:
            findings.append(Finding(GATE, "tests-failed", "tests", done["output"][-400:]))
        elif not count:
            findings.append(Finding(GATE, "no-test-result", "tests", "the command succeeded but reported no tests run"))
            result = MISSING
        else:
            result = PASS
    return GateResult(GATE, result, keys, findings, details, round(time.monotonic() - started, 4))
