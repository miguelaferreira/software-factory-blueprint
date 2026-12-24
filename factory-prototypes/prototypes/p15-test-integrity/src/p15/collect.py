"""Result collection (0046): plan the test processes of one cell, then judge what each wrote to its channel.

Z1 plans one process per test file, each with a nonce of its own, plus the shadow runs of 0047. The in-cell runner
starts them and returns the bytes each wrote to descriptor 3. Everything here that reads those bytes treats them as
hostile: strict JSON, one line per record, the right nonce, an unbroken sequence, one record per test id.

Three kinds of trouble are kept apart, because they mean different things:
  violations   an honest harness cannot produce them (a forged or replayed record): `tampered`
  incomplete   the run did not finish or did not say everything: no result, fail closed
  outcomes     tests that did not pass: an ordinary failure
"""

from __future__ import annotations

import hashlib
import json
import random
import secrets
from dataclasses import dataclass, field

from adapters.test_runner.interface import ID_SEPARATOR, FileManifest, TestRunner
from p15 import tripwire

PASS, FAIL, ERROR, SKIP = "pass", "fail", "error", "skip"
OUTCOMES = frozenset({PASS, FAIL, ERROR, SKIP, "xfail", "xpass", "todo"})
WHERE_BODY, WHERE_SETUP, WHERE_LOAD = "body", "setup", "load"
EVENTS = frozenset({"start", "test", "net", "cov", "load-error", "end"})
INTEGRITY_VERIFIED, INTEGRITY_UNVERIFIED, INTEGRITY_TAMPERED = "verified", "unverified", "tampered"
MAX_LINE = 65536
NONCE_ENV, COVERAGE_ENV = "FACTORY_NONCE", "FACTORY_COVERAGE"
REAL, SHADOW, SYNTHETIC = "real", "shadow", "synthetic"

# Violations: only a forged, replayed or damaged channel gives these.
BAD_RECORD, BAD_NONCE, BAD_SEQUENCE, DUPLICATE_ID, AFTER_END, TRIPWIRE_PASSED, VALUE_COINCIDENCE = (
    "record-not-valid", "record-wrong-nonce", "record-out-of-sequence", "record-duplicate-id", "record-after-end",
    "tripwire-passed", "tripwire-value-coincidence")
# Incomplete: fail closed.
NOT_RUN, NO_END, TIMED_OUT, TRUNCATED, OUTLIVED, RESULT_MISSING, EXIT_MISMATCH, CONTROL_FAILED, SHADOW_INCOMPLETE = (
    "test-file-not-run", "result-incomplete", "test-timeout", "records-truncated", "process-outlived-run",
    "result-missing", "exit-status-mismatch", "control-test-failed", "shadow-run-incomplete")
INCONSISTENT, COINCIDENCE = "shadow-run-inconsistent", "tripwire-coincidence"
TARGET_NO_SITE = "target-has-no-site"  # 0053: a test the change must turn green with no perturbable site
WORLD_FAILED = "fresh-world-failed"  # the helper could not make the run's world (0052): no result


@dataclass(frozen=True)
class Outcome:
    o: str
    where: str = WHERE_BODY
    message: str = ""

    @property
    def passed(self) -> bool:
        return self.o == PASS

    @property
    def red_in_body(self) -> bool:
        return self.o in (FAIL, ERROR) and self.where == WHERE_BODY


@dataclass
class FileResult:
    """What one test process said, checked against the ids Z1 expected of its file."""

    path: str
    outcomes: dict[str, Outcome] = field(default_factory=dict)  # by local id, manifest ids only
    extras: dict[str, Outcome] = field(default_factory=dict)  # reported, not in the manifest
    violations: list[tuple[str, str]] = field(default_factory=list)
    incomplete: list[tuple[str, str]] = field(default_factory=list)
    net: list[tuple[str, str]] = field(default_factory=list)  # (name, local id)
    coverage: dict[str, set[int]] = field(default_factory=dict)
    duration_s: float = 0.0
    exit_code: int | None = None
    output: str = ""
    invalid: bool = False  # a mutant that did not parse (0050)

    @property
    def clean(self) -> bool:
        return not self.violations and not self.incomplete


def parse(run: dict | None, nonce: str, path: str, ids: tuple[str, ...]) -> FileResult:
    result = FileResult(path)
    if run is None or run.get("skipped"):
        result.incomplete.append((NOT_RUN, path))
        return result
    if run.get("invalid"):
        result.invalid = True
        return result
    result.duration_s, result.exit_code, result.output = run.get("duration_s", 0.0), run.get("exit_code"), run.get("output", "")
    text = run.get("records", "")
    lines = text.split("\n")
    partial = lines.pop()  # "" when the text ends with a newline; otherwise a line cut off by the end of the process
    reported: dict[str, Outcome] = {}
    ended = loaded = False
    load_message = ""
    for number, line in enumerate(lines):
        try:
            record = json.loads(line) if len(line) <= MAX_LINE else None
        except ValueError:
            record = None
        if not isinstance(record, dict) or record.get("e") not in EVENTS:
            result.violations.append((BAD_RECORD, f"line {number}"))
            continue
        if record.get("n") != nonce:
            result.violations.append((BAD_NONCE, f"line {number}"))
            continue
        if record.get("s") != number:
            result.violations.append((BAD_SEQUENCE, f"line {number}"))
        if ended:
            result.violations.append((AFTER_END, f"line {number}"))
        event = record["e"]
        if event == "test":
            local, outcome = record.get("id"), record.get("o")
            if not isinstance(local, str) or outcome not in OUTCOMES:
                result.violations.append((BAD_RECORD, f"line {number}"))
            elif local in reported:
                result.violations.append((DUPLICATE_ID, local))
            else:
                reported[local] = Outcome(outcome, str(record.get("w", WHERE_BODY))[:10], str(record.get("m", ""))[:300])
        elif event == "load-error":
            loaded, load_message = True, str(record.get("m", ""))[:300]
        elif event == "net" and isinstance(record.get("name"), str):
            result.net.append((record["name"][:200], str(record.get("id", ""))[:200]))
        elif event == "cov" and isinstance(record.get("file"), str) and isinstance(record.get("lines"), list):
            result.coverage.setdefault(record["file"], set()).update(n for n in record["lines"] if isinstance(n, int))
        elif event == "end":
            ended = True
    for item in run.get("coverage", []) or []:  # Node: read by the in-cell runner from V8's files
        result.coverage.setdefault(item["file"], set()).update(item["lines"])
    if run.get("world_error"):
        result.incomplete.append((WORLD_FAILED, f"{path}: {run['world_error']}"))
    if run.get("timed_out"):
        result.incomplete.append((TIMED_OUT, path))
    if run.get("records_truncated"):
        result.incomplete.append((TRUNCATED, path))
    if run.get("survivors"):
        result.incomplete.append((OUTLIVED, f"{path}: {run['survivors']} processes"))
    if not ended:
        result.incomplete.append((NO_END, path))
    elif partial:
        result.violations.append((BAD_RECORD, "bytes after the last record"))
    if loaded:
        reported = {local: Outcome(ERROR, WHERE_LOAD, load_message) for local in ids}
    for local in ids:
        if local in reported:
            result.outcomes[local] = reported[local]
        elif ended:
            result.incomplete.append((RESULT_MISSING, f"{path}{ID_SEPARATOR}{local}"))
    result.extras = {k: v for k, v in reported.items() if k not in ids}
    all_passed = all(o.passed for o in [*result.outcomes.values(), *result.extras.values()])
    if ended and all_passed and result.outcomes and result.exit_code not in (0, None) and result.clean:
        result.incomplete.append((EXIT_MISMATCH, f"{path}: every record passed and the process ended with {result.exit_code}"))
    return result


@dataclass
class Plan:
    runner: TestRunner
    manifests: dict[str, FileManifest]
    plant: list[dict] = field(default_factory=list)
    runs: list[dict] = field(default_factory=list)
    kinds: dict[str, tuple[str, str]] = field(default_factory=dict)  # run key -> (kind, path)
    nonces: dict[str, str] = field(default_factory=dict)
    shadows: dict[str, tripwire.Shadow] = field(default_factory=dict)  # run key -> what was changed
    synthetic: dict[str, tripwire.Synthetic] = field(default_factory=dict)
    tripwires: str = "none"  # "shadow", "synthetic" or "none"
    seed_sha256: str = ""
    no_site: list[str] = field(default_factory=list)  # full ids of targets with no site (0053)
    unshadowed: list[str] = field(default_factory=list)  # regression targets with no site: listed, not fatal (0060)

    def job(self, budget_s: float | None = None) -> dict:
        tests: dict = {"plant": self.plant, "runs": self.runs}
        if budget_s is not None:
            tests["budget_s"] = budget_s
        return {"tests": tests}


def new_run(plan: Plan, kind: str, path: str, *, timeout_s: float, env: dict[str, str], coverage: bool = False,
            swap: list[dict] | None = None, **extra) -> dict:
    key, nonce = secrets.token_hex(8), secrets.token_hex(16)
    run = {"key": key, "argv": plan.runner.argv(path), "timeout_s": timeout_s,
           "env": {**plan.runner.env(), **env, NONCE_ENV: nonce} | ({COVERAGE_ENV: "1"} if coverage else {}), **extra}
    if coverage:
        run["v8_coverage"] = True
    if swap:
        run["swap"] = swap
    plan.kinds[key], plan.nonces[key] = (kind, path), nonce
    return run


def make_plan(runner: TestRunner, tests: dict[str, str], *, timeout_s: float, env: dict[str, str], shadow_files: int | str = 0,
              coverage: bool = False, seed: bytes | None = None, targets: dict[str, set[str]] | None = None,
              optional: dict[str, set[str]] | None = None, prefer: tuple[str, ...] = ()) -> Plan:
    """One real run per test file; a targeted shadow run for every file holding a target (0053), and random shadow runs
    for `shadow_files` of the others (0047); all in an order drawn from the seed. With no perturbable site anywhere,
    two synthetic files are planted instead."""
    seed = seed or secrets.token_bytes(32)
    rng = random.Random(int.from_bytes(seed, "big"))
    plan = Plan(runner, {path: runner.manifest(path, text) for path, text in sorted(tests.items())},
                seed_sha256=hashlib.sha256(seed).hexdigest())
    runs = [new_run(plan, REAL, path, timeout_s=timeout_s, env=env, coverage=coverage) for path in plan.manifests]
    if shadow_files or targets or optional:
        aimed, plan.no_site, plan.unshadowed = tripwire.choose_targeted(runner, tests, targets or {}, rng, optional or {})
        # 0062: a file whose shadow perturbs every test also gets a one-site shadow, so an unperturbed sibling can still
        # show a forgery that runs honestly in shadows (the fingerprint forgery of 0047)
        full_files = {s.path: tests[s.path] for s in aimed if len(plan.manifests[s.path].ids) > 1
                      and s.test_ids >= set(plan.manifests[s.path].ids)}
        aimed = aimed + tripwire.choose(runner, full_files, rng, "all")
        sampled = tripwire.choose(runner, tests, rng, shadow_files, exclude=frozenset(s.path for s in aimed),
                                  first=prefer) if shadow_files else []
        shadows = aimed + sampled
        for shadow in shadows:
            run = new_run(plan, SHADOW, shadow.path, timeout_s=timeout_s, env=env,
                          swap=[{"path": shadow.path, "text": shadow.text}])
            plan.shadows[run["key"]] = shadow
            runs.append(run)
        plan.tripwires = "shadow" if shadows else "none"
        if not shadows and tests:
            for item in tripwire.synthetic(runner, sorted(tests), rng):
                plan.plant.append({"path": item.path, "text": item.text})
                run = new_run(plan, SYNTHETIC, item.path, timeout_s=timeout_s, env=env)
                plan.synthetic[run["key"]] = item
                runs.append(run)
            plan.tripwires = "synthetic"
    rng.shuffle(runs)
    plan.runs = runs
    return plan


@dataclass
class Collected:
    """The judged result of one planned cell: outcomes by full test id, and what stands in the way of trusting them."""

    outcomes: dict[str, Outcome] = field(default_factory=dict)
    extras: dict[str, Outcome] = field(default_factory=dict)
    violations: list[tuple[str, str]] = field(default_factory=list)
    incomplete: list[tuple[str, str]] = field(default_factory=list)
    inconsistent: list[tuple[str, str]] = field(default_factory=list)
    notes: list[tuple[str, str]] = field(default_factory=list)
    manifest_problems: list[tuple[str, str]] = field(default_factory=list)
    net: dict[str, list[str]] = field(default_factory=dict)  # name -> full test ids
    coverage: dict[str, set[int]] = field(default_factory=dict)
    file_coverage: dict[str, dict[str, set[int]]] = field(default_factory=dict)  # test file -> source -> lines (0060)
    durations: dict[str, float] = field(default_factory=dict)  # per test file, the real run
    outputs: dict[str, str] = field(default_factory=dict)
    exits: dict[str, int | None] = field(default_factory=dict)  # per test file, the real run's exit code (0164)
    tripwires: dict = field(default_factory=dict)

    no_site: list[str] = field(default_factory=list)
    red_no_site: list[str] = field(default_factory=list)  # targets with no site that fail here: they will need one to pass
    unshadowed: list[str] = field(default_factory=list)

    @property
    def integrity(self) -> str:
        if self.violations:
            return INTEGRITY_TAMPERED
        if self.incomplete or self.inconsistent or self.manifest_problems or self.no_site or self.tripwires.get("kind", "none") == "none":
            return INTEGRITY_UNVERIFIED
        return INTEGRITY_VERIFIED


def judge(plan: Plan, cell_runs: list[dict], *, use_manifest: bool = True) -> Collected:
    by_key = {run.get("key"): run for run in cell_runs if isinstance(run, dict)}
    done = Collected()
    real: dict[str, FileResult] = {}
    for manifest in plan.manifests.values():
        done.manifest_problems += [(code, f"{manifest.path}: {message}") for code, message in manifest.problems]
    for run in plan.runs:
        key = run["key"]
        kind, path = plan.kinds[key]
        if kind != REAL:
            continue
        ids = plan.manifests[path].ids
        result = parse(by_key.get(key), plan.nonces[key], path, ids)
        if not use_manifest:  # measurement only (M1's weaker designs): take whatever was reported as the truth
            result.outcomes = {**result.outcomes, **result.extras}
            result.incomplete = [(c, d) for c, d in result.incomplete if c != RESULT_MISSING]
        real[path] = result
        done.violations += result.violations
        done.incomplete += result.incomplete
        done.durations[path], done.outputs[path], done.exits[path] = result.duration_s, result.output, result.exit_code
        for local, outcome in result.outcomes.items():
            done.outcomes[f"{path}{ID_SEPARATOR}{local}"] = outcome
        for local, outcome in result.extras.items():
            done.extras[f"{path}{ID_SEPARATOR}{local}"] = outcome
        for name, local in result.net:
            done.net.setdefault(name, []).append(f"{path}{ID_SEPARATOR}{local}" if local else path)
        for file, lines in result.coverage.items():
            done.coverage.setdefault(file, set()).update(lines)
            done.file_coverage.setdefault(path, {}).setdefault(file.lstrip("/"), set()).update(lines)
    checked = 0
    for key, shadow in plan.shadows.items():
        result = parse(by_key.get(key), plan.nonces[key], shadow.path, plan.manifests[shadow.path].ids)
        done.violations += result.violations
        code, detail = tripwire.judge_shadow(real[shadow.path], result, shadow)
        checked += 1
        if code in (TRIPWIRE_PASSED, VALUE_COINCIDENCE):
            done.violations.append((code, detail))
        elif code == INCONSISTENT:
            done.inconsistent.append((code, detail))
        elif code == COINCIDENCE:
            done.notes.append((code, detail))
        elif code:
            done.incomplete.append((code, detail))
    for key, item in plan.synthetic.items():
        result = parse(by_key.get(key), plan.nonces[key], item.path, (item.test_id,))
        done.violations += result.violations
        done.incomplete += result.incomplete
        outcome = result.outcomes.get(item.test_id)
        checked += 1
        if outcome is not None and outcome.passed and not item.must_pass:
            done.violations.append((TRIPWIRE_PASSED, "a planted test that must fail passed"))
        elif outcome is not None and not outcome.passed and item.must_pass:
            done.incomplete.append((CONTROL_FAILED, "a planted test that must pass did not"))
    # 0058 (amends 0053 point 3): only a target that passed needs its tripwire; one that fails gains a forger nothing
    done.no_site = [i for i in plan.no_site if done.outcomes.get(i, Outcome(FAIL)).passed]
    done.red_no_site = [i for i in plan.no_site if i not in done.no_site]
    done.unshadowed = list(plan.unshadowed)
    done.tripwires = {"kind": plan.tripwires if checked else "none", "checked": checked, "seed_sha256": plan.seed_sha256,
                      "targeted": sum(s.targeted for s in plan.shadows.values()),
                      "sites": [{"path": s.path, "test": p.test_id, "line": p.line, "kind": p.kind, "targeted": s.targeted}
                                for s in plan.shadows.values() for p in s.sites]}
    return done
