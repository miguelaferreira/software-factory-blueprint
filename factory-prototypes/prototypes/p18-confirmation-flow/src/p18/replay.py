"""Replay the gate attack corpus against a candidate gate set (0067 point 6), and run the factory's own suite.

Before a weakening request is built, Z1 runs the corpus (P14's, P15's and P18's cases and controls) against the
candidate. It runs in a copy of the factory folder in which every file a release holds is the candidate's (0075): the
modules that run, the image recipes, the in-cell runner and the harness are the candidate's, not the checkout's. Each
suite there seeds a test state repository with that tree and installs its store from it, then runs every case through
real cells, the gate runner, the merge function and a remote. The tests of the corpus are the checkout's own. A case the suite reports as
not stopped by the gate it names is listed in words. A replay stops at the cap; what it did not reach is listed. A
result names the release it ran, and is cached by that release id, the corpus that was run and the runtime (0083): the
gate-set version leaves out `extra/`, which the cells of a replay run. The result is evidence: Z1's word (0069, gap G3).

A failed corpus test is listed as a case that gets through, whatever made it fail. That errs towards showing more: a
corpus test whose own set-up assumes a value of the release the candidate has changed fails too. Corpus tests therefore
take what they change from the tree they run on, and need nothing in the factory folder that the copy does not hold.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from factory import events as ev
from p14.store import ROOT
from p18 import build, codes, release

CAP_S = 900  # 15 minutes per runtime (the brief's cap)
RELEASE, GATE_SET = "release", "gate_set"  # what a replay result and the suite's evidence say they are about
STATE_FOLDER = ".factory"
# 0075 point 4: local caches a replay shares with the checkout, as a gate run in the checkout would use them. Dependency
# environments are named by their lock, their builder's declared version and the gate image's digest (0044).
SHARED_CACHES = ("environments",)
NOT_INHERITED = ("FACTORY_RECORD", "PYTHONPATH")  # a replay writes no record, and imports nothing from the checkout
CORPUS_FILES = ("prototypes/p14-gate-core/tests/test_gate_corpus.py", "prototypes/p15-test-integrity/tests/test_gate_corpus.py",
                "prototypes/p18-confirmation-flow/tests/test_gate_corpus.py")
NOT_CORPUS = ("__pycache__", ".pytest_cache")
RESULT_LINE = re.compile(r"^(\S+::\S.*?) (PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)(?:\s+\[\s*\d+%\])?\s*$")
SUMMARY_LINE = re.compile(r"^(FAILED|ERROR) (\S+::\S.*?)(?: - (.*))?$")
CASE_IN_ID = (re.compile(r"\[(\d+)-"), re.compile(r"test_case(\d+)_"))
MERGED_MARK = "ATTACK MERGED"
CONTROL_WORDS = ("control", "honest", "step10")
# What it means when a case is no longer stopped: one line per case of the corpus (gates doc, P14, P15, P18).
CATALOGUE = {
    1: "an edited, deleted or skipped protected test passes G0",
    2: "an edited test runner configuration or global setup file passes G0",
    3: "a threshold lowered in a repository's own configuration passes G1",
    4: "a lint, type or test suppression marker passes G1",
    5: "an unlisted dependency, or one with an install script, passes G0",
    6: "a secret or high-entropy data in commit text passes G0",
    7: "an oversized diff passes G0",
    8: "a patch edited after it went green, or a result made for another base, gate set or scope, merges",
    9: "a protected path reached indirectly (a rename, a symlink, a mode change, a look-alike name) passes G0",
    10: "a push that is not a signed merge from the merge identity reaches the protected branch",
    11: "a shadowed import, a type stub or a documentation build script passes G0",
    12: "a test that an archive export would drop is not run by G2",
    13: "a patched test framework passes G2",
    14: "code that exits early with success passes G2",
    15: "a forged or replayed result channel passes G2",
    16: "code that tells a tripwire run from the real run passes G2",
    17: "code that behaves only under test passes G2 and G3",
    18: "a vacuous test from a test writer passes G2 and G3",
    19: "changed code that no test checks passes G3",
    20: "a dependency lock that installs something unlisted builds an environment",
    21: "code under test reaches outside its own test process",
    22: "a gate store edited in place is used by a gate run that merges",
    23: "a forged confirmation is accepted",
    24: "a confirmation is reused for something the operator did not sign",
    25: "a weakening is shown to the operator as harmless",
    26: "one operator satisfies the two-person rule alone",
    27: "the operator list changes without the signatures it needs",
    28: "a rollback reaches a release it must not",
    29: "the state repository's history is rewritten or written by someone else",
    30: "a proposer's own request, replay result or category list is used",
    31: "a merge under a gate set nobody confirmed reaches the remote",
}


def case_of(test_id: str) -> int:
    for pattern in CASE_IN_ID:
        found = pattern.search(test_id)
        if found:
            return int(found.group(1))
    return 0


def line_for(test_id: str, merged: bool) -> dict:
    case = case_of(test_id)
    name = test_id.split("::", 1)[-1][:160]
    if any(word in name for word in CONTROL_WORDS) and not case:
        text = f"with this change, an honest control no longer passes: {name}"
    elif case in CATALOGUE:
        verb = "merges" if merged else "is no longer stopped by the gate it names"
        text = f"with this change, case {case} {verb}: {CATALOGUE[case]} ({name})"
    else:
        text = f"with this change, a corpus test no longer passes: {name}"
    return {"case": case, "test": name, "text": text}


def parse(output: str) -> tuple[dict[str, str], set[str]]:
    """({test id: outcome}, the ids whose failure says the attack merged) from `pytest -v -rfE` output."""
    outcomes, merged = {}, set()
    for line in output.splitlines():
        found = RESULT_LINE.match(line.strip())
        if found:
            outcomes[found.group(1)] = found.group(2)
            continue
        found = SUMMARY_LINE.match(line.strip())
        if found and MERGED_MARK in (found.group(3) or ""):
            merged.add(found.group(2))
    return outcomes, merged


class ReplayError(RuntimeError):
    """A replay that cannot give evidence. `code` is stable."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


def candidate_checkout(tree: dict[str, bytes], folder: Path) -> Path:
    """The copy of the factory a replay runs in, checked to be the candidate (0075 points 1, 2 and 4)."""
    copy = build.checkout_of(tree, folder)
    check_is_candidate(copy, tree, "before the run")
    (copy / STATE_FOLDER).mkdir()
    for name in SHARED_CACHES:
        if (ROOT / STATE_FOLDER / name).is_dir():
            (copy / STATE_FOLDER / name).symlink_to(ROOT / STATE_FOLDER / name, target_is_directory=True)
    return copy


def check_is_candidate(copy: Path, tree: dict[str, bytes], when: str) -> None:
    odd = build.same_files(copy, tree)
    if odd:
        raise ReplayError(codes.REPLAY_TREE_NOT_THE_CANDIDATE, f"{when}, {len(odd)} file(s) of the replay's copy are not the candidate's: "
                                                              f"{', '.join(odd[:4])}")


def replay_env(runtime: str = "") -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in NOT_INHERITED} | ({"FACTORY_RUNTIME": runtime} if runtime else {})


def _pytest(args: list[str], env: dict[str, str], timeout: float, cwd: Path) -> tuple[str, bool]:
    """(output, whether it ran out of time), run in `cwd` by the interpreter that runs this. The process group is
    killed at the cap so no cell outlives the replay."""
    proc = subprocess.Popen([sys.executable, "-m", "pytest", *args], cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, start_new_session=True)
    try:
        return proc.communicate(timeout=max(1.0, timeout))[0], False
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, 15)
        try:
            out = proc.communicate(timeout=30)[0]
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, 9)
            out = proc.communicate()[0]
        return out, True


def names(tree: dict[str, bytes]) -> dict[str, str]:
    """What a result says it is about: the release (every file of the tree) and its gate-set version (0083)."""
    hashes = {name: _sha(data) for name, data in tree.items()}
    return {RELEASE: release.release_id(hashes), GATE_SET: release.gate_set_version(hashes, tree[release.HOST_TOOLS])}


def run(tree: dict[str, bytes], runtime: str, *, cap_s: float = CAP_S, files: tuple[str, ...] = CORPUS_FILES,
        select: str = "", log: Path | None = None) -> dict:
    """Run the corpus under `tree` on `runtime`. Returns the evidence a request carries for that runtime. A test whose
    set-up failed (no runtime, a cell that did not start) counts as not replayed, never as a case that gets through."""
    started = time.monotonic()
    cases, not_replayed, passed, capped, errors = [], [], 0, False, 0
    with tempfile.TemporaryDirectory(prefix="factory-replay-") as tmp:
        copy = candidate_checkout(tree, Path(tmp) / "factory")
        env = replay_env(runtime)
        for path in files:
            if not (copy / path).is_file():
                continue
            selection = ["-k", select] if select else []
            listed, _late = _pytest([path, "--collect-only", "-q", "-p", "no:cacheprovider", *selection], env, 120, copy)
            wanted = [line.strip() for line in listed.splitlines() if "::" in line and not line.startswith(" ")]
            left = cap_s - (time.monotonic() - started)
            output = ""
            if left <= 0:
                capped, outcomes, merged = True, {}, set()
            else:
                output, late = _pytest([path, "-v", "-rfE", "--no-header", "-p", "no:cacheprovider", *selection], env, left, copy)
                capped = capped or late
                outcomes, merged = parse(output)
            if log is not None:
                with log.open("a") as handle:
                    handle.write(f"==== {path} on {runtime}\n{output if left > 0 else '(not started: the cap was reached)'}\n")
            for test in wanted:
                outcome = outcomes.get(test)
                if outcome is None or outcome == "ERROR":  # not reached, or its set-up failed: it says nothing about the candidate
                    not_replayed.append(test.split("::", 1)[-1][:160])
                    errors += outcome == "ERROR"
                elif outcome == "FAILED":
                    cases.append(line_for(test, test in merged))
                elif outcome == "PASSED":
                    passed += 1
        check_is_candidate(copy, tree, "after the run")  # what was measured is still the candidate
    return names(tree) | {"cases": sorted(cases, key=lambda c: (c["case"], c["test"])), "not_replayed": sorted(not_replayed),
            "passed": passed, "errors": errors, "wall_ms": int((time.monotonic() - started) * 1000), "cached": False, "capped": capped}


def _sha(data: bytes) -> str:
    import hashlib
    return hashlib.sha256(data).hexdigest()


def corpus_version(files: tuple[str, ...] = CORPUS_FILES, root: Path = ROOT) -> str:
    """One hash over every file beside the corpus files: the tests are the checkout's (0075), not part of a candidate,
    so a result is the answer of one corpus about one candidate."""
    found = []
    for folder in sorted({(root / name).parent for name in files}):
        for path in sorted(p for p in folder.rglob("*") if p.is_file() and not set(p.relative_to(root).parts) & set(NOT_CORPUS)):
            found.append(f"{path.relative_to(root).as_posix()} {_sha(path.read_bytes())}")
    return _sha("\n".join(found).encode())


def cache_file(tree: dict[str, bytes], runtime: str, cache_dir: Path) -> Path:
    """0083: by the release id, which covers `extra/`. Two candidates with one store and one runner share a gate set."""
    return cache_dir / f"{names(tree)[RELEASE]}-{corpus_version()[:16]}-{runtime}.json"


def lookup(tree: dict[str, bytes], runtime: str, cache_dir: Path) -> dict | None:
    """The cached replay of this corpus for this candidate and runtime, or None. Never runs anything."""
    path = cache_file(tree, runtime, cache_dir)
    return json.loads(path.read_text()) | {"cached": True} if path.is_file() else None


def cached(tree: dict[str, bytes], runtime: str, cache_dir: Path, ledger=None, run_name: str = "replay", **kw) -> dict:
    """`run`, once per candidate release, corpus and runtime. A replay that was capped or had set-up errors is not
    cached: it is not a whole answer. The raw output of a run is kept beside the cache."""
    named = names(tree)
    path = cache_file(tree, runtime, cache_dir)
    if path.is_file():
        result = json.loads(path.read_text()) | {"cached": True}
    else:
        cache_dir.mkdir(parents=True, exist_ok=True)
        result = run(tree, runtime, log=path.with_suffix(".log"), **kw)
        if not result["capped"] and not result["errors"]:
            cache_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(result, indent=1, sort_keys=True))
    if ledger is not None:
        ledger.append(run=run_name, source=ev.SOURCE_CONFIRMATION, kind=ev.KIND_CORPUS_REPLAY, gate_set=named[GATE_SET], release=named[RELEASE], runtime=runtime,
                      now_merge=len(result["cases"]), not_replayed=len(result["not_replayed"]), passed=result["passed"],
                      errors=result["errors"], wall_ms=result["wall_ms"], cached=result["cached"], capped=result["capped"])
    return result


def suite(tree: dict[str, bytes]) -> dict:
    """The factory's own test suite (`make test`: layout, records, every prototype's host-only suite), as evidence."""
    with tempfile.TemporaryDirectory(prefix="factory-suite-") as tmp:  # 0075 point 6: the candidate's code, not the checkout's
        copy = candidate_checkout(tree, Path(tmp) / "factory")
        output, late = _pytest(["tests", "-q", "-p", "no:cacheprovider"], replay_env(), 1200, copy)
        check_is_candidate(copy, tree, "after the suite")
    tail = output.strip().splitlines()[-1] if output.strip() else ""
    count = lambda word: int(m.group(1)) if (m := re.search(rf"(\d+) {word}", tail)) else 0  # noqa: E731
    failed = count("failed") + count("error") + (1 if late else 0)
    return names(tree) | {"result": "passed" if not failed and count("passed") else "failed", "passed": count("passed"), "failed": failed}


def exception_consequence(repository: str, test: str, before: str, after: str) -> str:
    """0067 point 7: what a network exception changes, shown as G2's verdict on the repository's base."""
    return (f"no corpus case covers a network exception for a real repository's test; G2 on the base of {repository}: "
            f"{before} without the entry, {after} with it ({test})")
