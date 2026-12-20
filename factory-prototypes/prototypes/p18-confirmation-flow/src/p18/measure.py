"""M3 to M5 and the core size, as a signed measurement record (P18, "Measurements").

    python -m p18.measure [apple-container|podman] [--no-replay]

M3: the wall time of a corpus replay for a weakening request, per runtime, and the cache hit after it (the replays
`make p18-m2-prepare` made are reported with it). M4: what enforcement adds: the verifier, the gate runner's start
check, each hook's walk. M5: the differ's rule coverage of the gate store's fields. Core size: `p18.size`.
"""

from __future__ import annotations

import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

from factory.ledger import Ledger
from p14 import fixture
from p14.merge import MergeIdentity
from p14.store import ROOT, SOURCE_STORE
from p18 import apply as ap, build, differ, m2, records, release, replay, size, state as st
from p18.active import StateStore
from p18.gitread import Repo

REPEATS = 20
LISTED_FOR_NO_CHANGE = "cases_listed_for_a_change_of_no_behaviour"
M3_REQUEST = "lower-the-mutation-threshold"


def spread(values: list[float]) -> dict:
    return {"n": len(values), "median_ms": round(statistics.median(values) * 1000, 1), "min_ms": round(min(values) * 1000, 1),
            "max_ms": round(max(values) * 1000, 1)}


def timed(action, repeats: int = REPEATS) -> dict:
    found = []
    for _ in range(repeats):
        started = time.perf_counter()
        action()
        found.append(time.perf_counter() - started)
    return spread(found)


def m3(runtime: str, run: bool) -> dict:
    tree = build.tree()
    candidates = m2.weakening_candidates(tree)
    ledger = Ledger(m2.M2_DIR / "prepare-ledger.jsonl")
    rows = {}
    for name, candidate in candidates.items():
        found = replay.lookup(candidate, runtime, m2.CACHE)
        if found is None and run and name == M3_REQUEST:
            found = replay.cached(candidate, runtime, m2.CACHE, ledger, run_name=f"m3-{name}") | {"cached": False}
        if found is None:
            rows[name] = {"replayed": False}
            continue
        started = time.perf_counter()
        again = replay.lookup(candidate, runtime, m2.CACHE)
        rows[name] = {"replayed": True, "wall_s": round(found["wall_ms"] / 1000, 1), "now_get_through": len(found["cases"]),
                      "cases": sorted({c["case"] for c in found["cases"]}), "passed": found["passed"], "not_replayed": len(found["not_replayed"]),
                      "errors": found["errors"], "hit_the_cap": found["capped"], "cache_hit_on_the_next_call": again is not None,
                      "cache_lookup_ms": round((time.perf_counter() - started) * 1000, 1)}
    # A change of no behaviour lets nothing through. What its replay lists is the replay's own doing (the copy it runs
    # in, a corpus test that needs something the copy lacks), and every other request's list holds it too.
    noise = rows.get(m2.NO_BEHAVIOUR_CHANGE, {}).get("cases", [])
    return {"cap_s": replay.CAP_S, "runtime": runtime, "requests": rows, LISTED_FOR_NO_CHANGE: noise}


def m4() -> dict:
    """Host-only: a test state with a confirmed request, a protected remote pinned to it, and the timings a gate run and
    a push pay for the checks."""
    support = fixture.test_support()
    with tempfile.TemporaryDirectory(prefix="factory-m4-") as tmp:
        root = Path(tmp)
        tree = build.tree()
        factory = support.TestFactoryState.seed(root / "state", tree)
        changed = support.with_json(tree, "store/policy.json", lambda p: p["size"].update(max_files=20))
        started = time.perf_counter()
        request = ap.propose_release(factory.flow, changed)
        build_s = time.perf_counter() - started
        started = time.perf_counter()
        factory.confirm(request, support.ALICE)
        confirm_push_s = time.perf_counter() - started
        state = factory.flow.state()
        from p18 import verifier
        verify = timed(lambda: verifier.verify(state.repo, state.tip, state.control, state.history, request, int(time.time())))
        started = time.perf_counter()
        ap.apply(factory.flow, request)
        apply_push_s = time.perf_counter() - started
        store = ap.install(factory.flow, root / "gate-store")
        pin = factory.pin
        repo = Repo(Path(pin.repository))
        cold = timed(lambda: st.walk(Repo(Path(pin.repository)), pin.seed, Path(pin.signers)), 5)
        st.walk(repo, pin.seed, Path(pin.signers), cache=root / "walk-cache.json")
        warm = timed(lambda: st.walk(Repo(Path(pin.repository)), pin.seed, Path(pin.signers), cache=root / "walk-cache.json"))
        reader = StateStore(pin, root / "reader-cache.json")
        gate_set = store.gate_set_version()
        reader.problem(gate_set)
        memo = timed(lambda: reader.problem(gate_set))
        hashing = timed(store.gate_set_version, 5)
        identity = MergeIdentity(root / "keys").ensure()
        remote, _base = fixture.seed(root / "product", None, identity, pin) if (root / "product").mkdir() is None else (None, None)
        import subprocess
        clone = root / "product" / "gate.git"
        subprocess.run(["git", "clone", "-q", "--bare", remote.url, str(clone)], check=True, capture_output=True)
        from p14.gitutil import git

        def push_a_merge() -> float:
            env = {"GIT_DIR": str(clone)}
            person = {"GIT_AUTHOR_NAME": "m", "GIT_AUTHOR_EMAIL": "m@x.invalid", "GIT_COMMITTER_NAME": "m", "GIT_COMMITTER_EMAIL": "m@x.invalid"}
            base = remote.tip(fixture.BRANCH)
            tree_id = git(["rev-parse", f"{base}^{{tree}}"], env=env).stdout.decode().strip()
            sign = ["-c", "gpg.format=ssh", "-c", f"user.signingkey={identity.private}", "commit-tree", "-S", tree_id]
            work = git([*sign, "-p", base, "-m", "task"], env=env | person).stdout.decode().strip()
            merge = git([*sign, "-p", base, "-p", work, "-m", f"merge\n\nFactory-Gate-Set: {gate_set}\n"], env=env | person).stdout.decode().strip()
            started = time.perf_counter()
            subprocess.run(["git", "--git-dir", str(clone), "push", "-q", remote.url, f"{merge}:refs/heads/{fixture.BRANCH}"], check=True,
                           capture_output=True)
            return time.perf_counter() - started
        pushes = [push_a_merge() for _ in range(6)]
        return {"state": {"commits_after_the_seed": len(repo.commits(pin.seed, state.tip)) + 1, "release_tree_files": len(tree)},
                "request_build_and_push_ms": round(build_s * 1000), "confirmation_push_through_the_state_hook_ms": round(confirm_push_s * 1000),
                "apply_push_through_the_state_hook_ms": round(apply_push_s * 1000), "verifier_one_request": verify,
                "walk_from_the_seed_no_cache": cold, "walk_with_the_verified_prefix_cached": warm,
                "gate_runner_start_check": {"state_read_same_tip": memo, "hashing_store_and_runner_code": hashing},
                "remote_hook_merge_push": {"first_push_cold_state_walk_ms": round(pushes[0] * 1000), "later_pushes": spread(pushes[1:]),
                                           "note": "the whole push, of which the state walk is the part P18 added; P14's hook was not kept to compare"}}


def m5() -> dict:
    files = {release.STORE + p.relative_to(SOURCE_STORE).as_posix(): p.read_bytes() for p in sorted(SOURCE_STORE.rglob("*")) if p.is_file()}
    per_file = {name: differ.coverage(name, data) for name, data in files.items()}
    fields = sum(c["fields"] for c in per_file.values() if not c["whole_file"])
    ruled = sum(c["with_rule"] for c in per_file.values() if not c["whole_file"])
    return {"policy_files": {n: {"fields": c["fields"], "with_rule": c["with_rule"], "no_rule": c["no_rule"]} for n, c in per_file.items() if not c["whole_file"]},
            "fields_with_a_rule": ruled, "fields": fields, "fields_treated_as_unknown": fields - ruled,
            "files_compared_whole_any_change_weakens": sorted(n for n, c in per_file.items() if c["whole_file"]),
            "outside_the_store": "every file under runner/, extra/, host-tools.json and images.json is compared whole: any change weakens"}


def main(argv: list[str]) -> int:
    runtime_name = next((a for a in argv if not a.startswith("--")), "apple-container")
    from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
    from adapters.sandbox.podman.adapter import PodmanRuntime
    runtime = (PodmanRuntime if runtime_name == "podman" else AppleContainerRuntime)()
    metrics = {"M3": m3(runtime_name, "--no-replay" not in argv), "M4": m4(), "M5": m5(), "core_size": size.measure()}
    print(json.dumps({k: v for k, v in metrics.items() if k != "core_size"}, indent=1))
    print(json.dumps({k: metrics["core_size"][k] for k in ("core_total", "flow_total", "adapters_total")}))
    try:
        runtime.ensure_ready()
        found = records.conditions(runtime)
    except Exception as exc:  # noqa: BLE001 - the host-only measurements stand without a runtime
        found = records.conditions() | {"sandbox_runtime": {"name": runtime_name, "unavailable": str(exc)[:200]}}
    path = records.write(f"m3-m5-{runtime_name}", metrics, found)
    print(f"recorded: {path.relative_to(ROOT)}")
    return exit_code(metrics)


def exit_code(metrics: dict) -> int:
    if metrics["M3"][LISTED_FOR_NO_CHANGE]:
        print(f"the replay of a change of no behaviour ({m2.NO_BEHAVIOUR_CHANGE}) lists case(s) {metrics['M3'][LISTED_FOR_NO_CHANGE]}: "
              "the replay itself is wrong, and so is every list above", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
