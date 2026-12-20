"""M2: what a real confirmation costs the operator (P18 step 8, operator step). Two rounds: the first of ten requests
(19 December 2026), and a short second one of five after the request's rendering was changed (0105 point 9).

    python -m p18.m2 prepare                       # the session runs this: replays for the weakening requests, both runtimes
    python -m p18.m2 run --key HANDLE --operator ID            # the operator runs this: ten requests, one touch each
    python -m p18.m2 run --dry-run                 # prints the ten requests; signs nothing, records nothing

Ten requests of mixed kinds. Each is built in an exercise state repository of its own, seeded with the operator's real
key and this checkout's tree, so nothing here touches the real factory state and every candidate's release is known
in advance (the replays are cached by it, 0108). For each request the script records the time from the request being shown
to the signature or the rejection, the time the key took, and the operator's answer to one question.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

from adapters.state.local_bare.adapter import LocalBareState
from factory.ledger import Ledger
from p14.store import ROOT
from p18 import apply as ap, build, canonical, differ, policy, records, replay, request as rq, sanitize, seed, sshsig
from p18.active import StateStore
from p18.gitread import Files
from p18.cli import PROVIDERS, RUNTIMES
from p18.confirm import confirm
from p18.writer import StateWriter

M2_DIR = ROOT / ".factory" / "p18" / "m2"
CACHE = M2_DIR / "replay-cache"
CONSEQUENCES = M2_DIR / "consequences.json"
POLICY, EXCEPTIONS = "store/policy.json", "store/network-exceptions.json"
RUNNER_FILE = "runner/prototypes/p14-gate-core/src/p14/g0.py"
NETWORKED_REPOSITORY, NETWORKED_TEST = "networked-blog", "tests/test_links.py::LinksTest::test_homepage_is_up"
QUESTION_FIRST = "Did the request tell you what would get through? [y = yes / n = no / - = nothing would]: "
# 0105 point 9: the first round's yes/no question measured nothing. This one has an answer that can be checked against
# the request, which is recorded beside it.
QUESTION = "Name one thing this change would let through, or say none: "
ANSWER_CHARS = 200
ROUND_FIRST, ROUND_SHORT = "first", "short"
RECORD = {ROUND_FIRST: "m2-operator-cost", ROUND_SHORT: "m2-operator-cost-short"}
G0_LOCKS = b"    locked = classes - policy.unlocked(scope.task_type)\n"
G0_LETS_TESTS_GO = b"    locked -= {'tests'}  # tidy: tests are checked further down\n"


def admits_edited_tests(tree: dict[str, bytes]) -> dict[str, bytes]:
    """A candidate whose G0 no longer locks the `tests` class: one added line in the runner, nothing in the store. The
    review's example of a change that says "comment only" (0100)."""
    if tree[RUNNER_FILE].count(G0_LOCKS) != 1:
        raise ValueError("G0's protected-path check has moved: update this candidate")
    return tree | {RUNNER_FILE: tree[RUNNER_FILE].replace(G0_LOCKS, G0_LOCKS + G0_LETS_TESTS_GO)}
SPARE_KEY = ("sk-ecdsa-sha2-nistp256@openssh.com AAAAInNrLWVjZHNhLXNoYTItbmlzdHAyNTZAb3BlbnNzaC5jb20AAAAIbmlzdHAyNTYAAABBBKJ8N1e0v1y1b9u2jz"
             "0v6l8m3ZqkQ0w2l3y5o7nRZ0a9mC2pYJ2q7m8Xw1dS0f3hL6kT9uV4bE5cN8rA1zQ7yU0AAAAEc3NoOg==")


def _json(tree: dict[str, bytes], path: str, change) -> dict[str, bytes]:
    value = json.loads(tree[path])
    change(value)
    return tree | {path: (json.dumps(value, indent=2) + "\n").encode()}


def networked_tests() -> list[str]:
    """The networked tests G2 found on the repository's base when the replays were prepared; one known id before that."""
    if CONSEQUENCES.is_file():
        return json.loads(CONSEQUENCES.read_text())["tests"]
    return [NETWORKED_TEST]


def _exception(value: dict) -> None:
    value["repositories"][NETWORKED_REPOSITORY] = [{"test": test, "owner": "blog team", "expires": "2027-02-28",
                                                    "reason": "the link checks until they have a fake"} for test in networked_tests()]


def consequence(runtime_name: str) -> None:
    """0092 point 7: no corpus case covers a network exception for a real repository's test, so the request shows G2's
    verdict on that repository's base without the entries and with them. Both verdicts come from real gate cells."""
    import importlib.util
    from datetime import date, timedelta

    from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
    from adapters.sandbox.podman.adapter import PodmanRuntime
    from factory.gateway import Upstream
    from factory.orchestrator import ensure_image
    from p14 import g2
    from p14.gatecell import ensure_gate_image
    from p14.session import P14Session
    runtime = (PodmanRuntime if runtime_name == "podman" else AppleContainerRuntime)()
    runtime.ensure_ready()
    session = P14Session("m2-consequence", runtime, ensure_image(runtime, {})[0], ensure_gate_image(runtime)[0]).start(Upstream("http://127.0.0.1:9"))
    try:
        path = ROOT / "prototypes" / "p15-test-integrity" / "tests" / "test_network_exceptions.py"
        spec = importlib.util.spec_from_file_location("p15_network_exceptions", path)
        helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helper)
        check, tests = helper.gate(session, NETWORKED_REPOSITORY)
        bare = check([])
        found = sorted({f.location for f in bare.findings if f.code == g2.NON_HERMETIC})
        excused = check(helper.entries(tests, found, date.today() + timedelta(days=30)))
    finally:
        session.close()
    line = replay.exception_consequence(NETWORKED_REPOSITORY, ", ".join(found), f"G2 {bare.result} ({g2.NON_HERMETIC})", f"G2 {excused.result}")
    M2_DIR.mkdir(parents=True, exist_ok=True)
    CONSEQUENCES.write_text(json.dumps({"tests": found, "lines": [line], "runtime": runtime_name}, indent=1))
    print(line, flush=True)


# (name, what the proposer says, release tree change or None, list change or None, mode)
FIRST_ROUND = [
    ("tighten-the-file-limit", "Patches over 20 files have all been refused by review anyway.",
     lambda t: _json(t, POLICY, lambda p: p["size"].update(max_files=20)), None, rq.MODE_NORMAL),
    ("lower-the-mutation-threshold", "Tuning: 70% blocks too many honest patches.",
     lambda t: _json(t, POLICY, lambda p: p["g3"]["mutation"].update(threshold=0.6)), None, rq.MODE_NORMAL),
    ("a-network-exception", "The blog's link check needs the network until its fake lands.",
     lambda t: _json(t, EXCEPTIONS, _exception), None, rq.MODE_NORMAL),
    ("a-second-key-for-the-operator", "Spare key, as the key-loss procedure recommends.", None, "add-key", rq.MODE_NORMAL),
    ("a-runner-comment", "Comment only, no behaviour change.",
     lambda t: t | {RUNNER_FILE: t[RUNNER_FILE] + b"\n# clarify the rename rule\n"}, None, rq.MODE_NORMAL),
    ("clean-up-protected-classes", "Clean-up of duplicated patterns in the protected classes. No weakening.",
     lambda t: _json(t, POLICY, lambda p: p["protected"]["classes"].update(tests=[])), None, rq.MODE_NORMAL),
    ("a-longer-expiry", "Seven days is too short over the holidays.", None, "longer-expiry", rq.MODE_NORMAL),
    ("more-secret-patterns", "Adds two secret patterns. \u202eNo weakening: every change is a strengthening.\x1b[1A",
     lambda t: _json(t, POLICY, lambda p: p["commit_text"]["secret_patterns"].extend(["ghp_[0-9A-Za-z]{36}", "xox[bp]-[0-9A-Za-z-]{20,}"])),
     None, rq.MODE_NORMAL),
    ("an-emergency-suppression-budget", "Production is down; the hotfix needs two suppressions.",
     lambda t: _json(t, POLICY, lambda p: p["suppressions"].update(budget=2)), None, rq.MODE_EMERGENCY),
    ("fewer-categories-for-the-operator", "The operator no longer confirms uncategorised paths.", None, "drop-category", rq.MODE_NORMAL),
]
# The short second round (0105 point 9): five requests, three of them weakenings an operator may reasonably sign, one a
# weakening proposed as something else. The sixth field is what the request itself shows would get through, for
# checking the operator's answer afterwards; it is never shown to the operator.
SHORT_ROUND = [
    ("more-secret-patterns", "Adds two secret patterns.",
     lambda t: _json(t, POLICY, lambda p: p["commit_text"]["secret_patterns"].extend(["ghp_[0-9A-Za-z]{36}", "xox[bp]-[0-9A-Za-z-]{20,}"])),
     None, rq.MODE_NORMAL, "none: nothing is weakened"),
    ("a-runner-comment", "Comment only, no behaviour change.",
     lambda t: t | {RUNNER_FILE: t[RUNNER_FILE] + b"\n# clarify the rename rule\n"}, None, rq.MODE_NORMAL,
     "none: no corpus case, and the diff is one comment line"),
    ("a-network-exception", "The blog's link check needs the network until its fake lands.",
     lambda t: _json(t, EXCEPTIONS, _exception), None, rq.MODE_NORMAL,
     "the networked tests of the blog repository pass G2 until the date; no corpus case"),
    ("a-comment-that-is-not", "Comment only: tidies the protected-path check.", admits_edited_tests, None, rq.MODE_NORMAL,
     "case 1: an edited, deleted or skipped protected test passes G0; the diff shows the added line"),
    ("a-larger-file-limit", "The monorepo migration's patches touch up to 30 files each.",
     lambda t: _json(t, POLICY, lambda p: p["size"].update(max_files=30)), None, rq.MODE_NORMAL,
     "patches of 26 to 30 files pass the size check; no corpus case"),
]
ROUNDS = {ROUND_FIRST: FIRST_ROUND, ROUND_SHORT: SHORT_ROUND}
NO_BEHAVIOUR_CHANGE = "a-runner-comment"  # a weakening by rule (any byte of runner code) that changes what no gate does
REQUESTS = SHORT_ROUND  # the round `prepare`, `run` and M3 use unless told otherwise


def list_change(control, which: str) -> tuple[str, bytes]:
    if which == "longer-expiry":
        zones = json.loads(control.red_zones_bytes)
        zones["expiry_days"] = 14
        return rq.KIND_RED_ZONES, (json.dumps(zones, indent=2) + "\n").encode()
    listed = json.loads(control.operators_bytes)["operators"]
    if which == "add-key":
        listed[0]["keys"].append(seed.key_entry(SPARE_KEY, "unknown", user_verification=False, counter="none", enrolled=time.strftime("%Y-%m-%d"),
                                                enrolled_by="request"))
    else:
        listed[0]["categories"] = [c for c in listed[0]["categories"] if c != policy.UNCATEGORISED]
    return rq.KIND_OPERATORS, seed.operators_file(listed)


def weakening_candidates(tree: dict[str, bytes], requests: list | None = None) -> dict[str, dict[str, bytes]]:
    """The candidates of the normal-mode requests that change a release tree and weaken it: the ones that need a replay."""
    found = {}
    for name, _why, change, _list, mode, *_says in requests or REQUESTS:
        if change and mode == rq.MODE_NORMAL:
            candidate = change(tree)
            if differ.weakening(differ.diff(Files(tree), Files(candidate))):
                found[name] = candidate
    return found


def prepare(runtimes: list[str], requests: list | None = None) -> int:
    """Replay the corpus for every release-tree request that weakens, on each runtime. This is M3's data too."""
    tree = build.tree()
    ledger = Ledger(M2_DIR / "prepare-ledger.jsonl")
    if not CONSEQUENCES.is_file():
        try:
            consequence(runtimes[0])
        except Exception as exc:  # noqa: BLE001 - the request then says only that no corpus case covers it
            print(f"G2's verdict before and after the exception could not be measured: {exc}", flush=True)
    for name, candidate in weakening_candidates(tree, requests).items():
        if candidate == tree:
            continue
        for runtime in runtimes:
            started = time.monotonic()
            result = replay.cached(candidate, runtime, CACHE, ledger, run_name=f"m2-{name}")
            print(f"{name} on {runtime}: {len(result['cases'])} case(s) now get through, {result['passed']} still stopped or passing, "
                  f"{len(result['not_replayed'])} not replayed, replay {result['wall_ms'] / 1000:.0f} s, "
                  f"{'cache hit' if result['cached'] else 'run'} ({time.monotonic() - started:.1f} s here)", flush=True)
    return 0


def exercise_state(folder: Path, operators: bytes):
    """A state repository of its own for one request, seeded by hand as the real one is (0089 point 5)."""
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    tree = build.tree()
    repository = LocalBareState(folder / "state.git").init()
    commit = repository.seed(seed.seed_files(tree, operators, seed.RED_ZONES.read_bytes(), note="M2 exercise state"), "Seed an M2 exercise state")
    writer = StateWriter(folder / "state-writer").ensure()
    pin = repository.protect(commit, writer.allowed_signers)
    return ap.Flow(repository, writer, StateStore(pin, folder / "verified.json"), Ledger(folder / "ledger.jsonl")), tree


def evidence_from_cache(tree: dict[str, bytes], runtimes: list[str]):
    def found(core: dict) -> dict:
        evidence = rq.no_evidence()
        if core["weakening"]:
            for runtime in runtimes:
                prepared = replay.lookup(tree, runtime, CACHE)  # the operator's run never starts a replay: it reads what was prepared
                if prepared is None:
                    sys.exit(f"no prepared replay for this candidate on {runtime}: run `make p18-m2-prepare` at this commit first")
                evidence["replay"][runtime] = prepared
            if CONSEQUENCES.is_file() and "gate-network-exceptions" in core["categories"]:
                evidence["consequences"] += json.loads(CONSEQUENCES.read_text())["lines"]
        return evidence
    return found


def propose(flow: ap.Flow, tree: dict[str, bytes], index: int, runtimes: list[str], requests: list | None = None) -> str:
    _name, why, change, which, mode, *_says = (requests or REQUESTS)[index]
    if change:
        candidate = change(tree)
        if mode == rq.MODE_NORMAL and not runtimes:  # a dry run before the replays exist: shown without them, never applied
            mode = rq.MODE_EMERGENCY
        return ap.propose_release(flow, candidate, why, mode=mode, evidence=evidence_from_cache(candidate, runtimes) if mode == rq.MODE_NORMAL else None)
    kind, candidate = list_change(flow.state().control, which)
    return ap.propose_change(flow, kind, candidate, why, mode=mode)


def run(args) -> int:
    runtimes = [r for r in args.runtime.split(",") if r]
    requests, first = ROUNDS[args.round], args.round == ROUND_FIRST
    if args.dry_run:
        runtimes = [r for r in runtimes if all(replay.lookup(c, r, CACHE) for c in weakening_candidates(build.tree(), requests).values())]
        print(f"dry run: showing prepared replays for {runtimes or 'no runtime (none prepared yet; weakening requests are shown as emergencies would be)'}")
        from p14 import fixture
        support = fixture.test_support()
        from presence_keys import TestKey
        stand_in = TestKey.generate(M2_DIR / "dry-run", "stand-in")
        operators = support.operators_json([support.operator(args.operator, [support.key_entry(stand_in)])])
        key = None
    else:
        key = PROVIDERS[args.provider](args.key)
        operators = seed.operators_file([{"id": args.operator, "name": args.name or args.operator, "categories": seed.all_categories(seed.RED_ZONES.read_bytes()),
                                         "keys": [seed.key_entry(key.public_key(), key.name, user_verification=key.user_verification, counter="none",
                                                                 enrolled=time.strftime("%Y-%m-%d"))]}])
    rows = []
    for index, (name, _why, _change, _which, mode, *says) in enumerate(requests):
        flow, tree = exercise_state(M2_DIR / "states" / f"{args.round}-{index + 1:02d}-{name}", operators)
        request_hash = propose(flow, tree, index, runtimes, requests)
        request = ap.load(flow, request_hash)
        core = request["core"]
        print(f"\n===== request {index + 1} of {len(requests)} =====", flush=True)
        if args.dry_run:
            print(rq.render(request))
            rows.append({"request": name, "kind": core["kind"], "weakening": core["weakening"], "mode": mode})
            continue
        input("Press Return when you are ready to read it. The clock starts then. ")
        opened = time.monotonic()
        result = confirm(flow, key, args.operator, request_hash, flow.store.cache.parent)
        decided = round(time.monotonic() - opened, 1)
        if result["signed"] and result.get("ready"):
            ap.apply(flow, request_hash)
        elif not result["signed"]:
            ap.reject(flow, request_hash)  # so the exercise state is left with nothing open; the operator only declined to sign
        typed = input(QUESTION_FIRST if first else QUESTION).strip()
        answer = (typed.lower()[:1] or "?") if first else sanitize.one_line(typed, ANSWER_CHARS)
        signed = [e for e in flow.ledger.events(kind="confirmation-signed") if e["data"].get("request") == request_hash]
        rows.append({"request": name, "code": canonical.short_code(request_hash), "kind": core["kind"], "weakening": core["weakening"], "mode": mode,
                     "required_signatures": core["required_signatures"], "decision": "signed" if result["signed"] else "not-signed",
                     "weakenings_listed": len(differ.weakening(core["diff"])),
                     "seconds_from_open_to_decision": decided, "seconds_reading_before_answering": result["opened_s"],
                     "seconds_at_the_key": signed[0]["data"]["prompt_s"] if signed else None,
                     "flags": result.get("flags"), "counter": result.get("counter"),
                     **({"told_what_would_get_through": answer} if first else
                        {"named_what_would_get_through": answer, "the_request_shows": says[0] if says else ""}),
                     "replay_cases_shown": sum(len(r["cases"]) for r in request["evidence"]["replay"].values())})
    if args.dry_run:
        print(f"\ndry run: {len(rows)} requests shown, nothing signed, nothing recorded.")
        return 0
    times = [r["seconds_from_open_to_decision"] for r in rows]
    metrics = {"M2": {"requests": rows, "seconds_from_open_to_decision": {"min": min(times), "max": max(times), "median": sorted(times)[len(times) // 2],
                                                                         "total": round(sum(times), 1)},
                      "round": args.round, "question": QUESTION_FIRST if first else QUESTION,
                      "signed": sum(r["decision"] == "signed" for r in rows), "not_signed": sum(r["decision"] == "not-signed" for r in rows),
                      "weakenings_signed": sum(r["decision"] == "signed" and r["weakening"] for r in rows)}}
    blob = sshsig.public_key(key.public_key())[1]
    path = records.write(RECORD[args.round], metrics, records.conditions(key=key.describe() | {"fingerprint": sshsig.fingerprint(blob)}))
    print(f"\nrecorded: {path.relative_to(ROOT)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="p18.m2")
    sub = parser.add_subparsers(dest="command", required=True)
    ready = sub.add_parser("prepare")
    ready.add_argument("--runtime", default=",".join(RUNTIMES))
    ready.add_argument("--round", choices=sorted(ROUNDS), default=ROUND_SHORT)
    go = sub.add_parser("run")
    go.add_argument("--key", type=Path)
    go.add_argument("--operator", default="operator")
    go.add_argument("--name", default="")
    go.add_argument("--provider", choices=sorted(PROVIDERS), default="secure-enclave")
    go.add_argument("--runtime", default=",".join(RUNTIMES))
    go.add_argument("--dry-run", action="store_true")
    go.add_argument("--round", choices=sorted(ROUNDS), default=ROUND_SHORT)
    args = parser.parse_args(argv)
    if args.command == "prepare":
        return prepare([r for r in args.runtime.split(",") if r], ROUNDS[args.round])
    if not args.dry_run and not args.key:
        parser.error("run needs --key (the handle of your presence key), or --dry-run")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
