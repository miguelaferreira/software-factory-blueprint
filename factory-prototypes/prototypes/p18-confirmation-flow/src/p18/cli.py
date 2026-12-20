"""The confirmation flow from a shell: `python -m p18.cli <command>` (see `make p18-request`, `make p18-operator`).

Every command works on the factory state in `--state-dir` (default `.factory/state`): the bare state repository, the
pin of its seed, the ledger of the flow, and the lock for signing. The real gate store is installed from it to
`.factory/gate-store`. Commands that sign need the operator's key handle and a touch; nothing else here does.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from adapters.presence.fido2.adapter import Fido2Key
from adapters.presence.secure_enclave.adapter import SecureEnclaveKey
from adapters.state.interface import StatePin
from adapters.state.local_bare.adapter import HOOK_IN_RELEASE as STATE_HOOK_IN_RELEASE, LocalBareState
from factory.ledger import Ledger
from p14.store import ROOT, SOURCE_STORE
from p18 import apply as ap, build, canonical, health, posthoc, replay, request as rq, rollback as rb, state as st, verifier
from p18.active import StateStore
from p18.confirm import confirm
from p18.writer import StateWriter

STATE_DIR = ROOT / ".factory" / "state"
KEY_DIR = ROOT / ".factory" / "keys"
GATE_STORE = ROOT / ".factory" / "gate-store"
PIN_FILE, REPOSITORY, LEDGER = "pin.json", "state.git", "ledger.jsonl"
LIST_KINDS = {"operators": rq.KIND_OPERATORS, "red-zones": rq.KIND_RED_ZONES}
PROVIDERS = {"secure-enclave": SecureEnclaveKey, "fido2": Fido2Key}
RUNTIMES = ("apple-container", "podman")


STATE_DOES_NOT_VERIFY = "the factory state does not verify from its seed"
WHAT_THEN = ("If the code of this checkout changed how a request is computed or shown, the history made before no longer verifies "
             "and the operator seeds anew (host/p18/reseed-state.sh). If it did not, treat this as a security event.")


def open_flow(state_dir: Path) -> ap.Flow:
    pin_path = state_dir / PIN_FILE
    if not pin_path.is_file():
        sys.exit(f"no factory state at {state_dir}: the operator seeds it first (host/p18/seed-state.sh)")
    pin = json.loads(pin_path.read_text())
    writer = StateWriter(KEY_DIR).ensure()
    repository = LocalBareState(Path(pin["repository"]))
    store = StateStore(StatePin(pin["repository"], pin["seed"], str(writer.allowed_signers)), state_dir / "verified.json")
    return ap.Flow(repository, writer, store, Ledger(state_dir / LEDGER))


def resolve(flow: ap.Flow, name: str) -> str:
    """A request by its hash, a prefix of it, or its short code."""
    known = list(flow.state().history.requests)
    found = [h for h in known if h.startswith(name.lower()) or canonical.short_code(h) == name.upper()]
    if len(found) != 1:
        sys.exit(f"{name}: {len(found)} requests match")
    return found[0]


def evidence_for(tree: dict[str, bytes], runtimes: list[str], cache: Path, ledger, with_suite: bool):
    def build_evidence(core: dict) -> dict:
        found = rq.no_evidence()
        if core["weakening"]:
            for runtime in runtimes:
                print(f"replaying the gate attack corpus against the candidate on {runtime} (up to {replay.CAP_S // 60} minutes) ...", flush=True)
                found["replay"][runtime] = replay.cached(tree, runtime, cache, ledger)
        if with_suite:
            print("running the factory test suite ...", flush=True)
            found["suite"] = replay.suite(tree)
        return found
    return build_evidence


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="p18")
    parser.add_argument("--state-dir", type=Path, default=STATE_DIR)
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("request", help="build a request from the factory tree as it is in this checkout")
    make.add_argument("--store", type=Path, default=SOURCE_STORE)
    make.add_argument("--rationale", default="")
    make.add_argument("--emergency", action="store_true")
    make.add_argument("--runtime", default=",".join(RUNTIMES))
    make.add_argument("--no-suite", action="store_true")
    for name in ("show", "reject", "apply", "posthoc"):
        sub.add_parser(name).add_argument("request")
    sign = sub.add_parser("confirm")
    sign.add_argument("request")
    sign.add_argument("--operator", required=True)
    sign.add_argument("--key", type=Path, required=True, help="the key handle file ssh-keygen exported")
    sign.add_argument("--provider", choices=sorted(PROVIDERS), default="secure-enclave")
    for name in ("list", "status", "install", "health", "reinstall-hooks"):
        sub.add_parser(name)
    lists = sub.add_parser("request-list", help="propose a change to the operator list or the Red Zone list from a file")
    lists.add_argument("--kind", required=True, choices=sorted(LIST_KINDS))
    lists.add_argument("file", type=Path)
    lists.add_argument("--rationale", default="")
    regress = sub.add_parser("regression", help="stand-in for the monitor: write the typed signal a rollback needs")
    regress.add_argument("--metric", required=True)
    regress.add_argument("--baseline", type=int, required=True)
    regress.add_argument("--observed", type=int, required=True)
    sub.add_parser("rollback").add_argument("--signal", type=int, required=True, help="the ledger sequence number of the monitor's signal")
    revoke = sub.add_parser("revoke")
    revoke.add_argument("release")
    revoke.add_argument("--reason", required=True)
    args = parser.parse_args(argv)
    flow = open_flow(args.state_dir)
    state = flow.state()
    now = int(time.time())
    if args.command == "request":
        tree = build.tree(args.store)
        mode = rq.MODE_EMERGENCY if args.emergency else rq.MODE_NORMAL
        evidence = evidence_for(tree, [r for r in args.runtime.split(",") if r] if not args.emergency else [],
                                args.state_dir / "replay-cache", flow.ledger, not args.no_suite and not args.emergency)
        request_hash = ap.propose_release(flow, tree, args.rationale, mode=mode, evidence=evidence)
        print(rq.render(ap.load(flow, request_hash)))
    elif args.command == "request-list":
        print(rq.render(ap.load(flow, ap.propose_change(flow, LIST_KINDS[args.kind], args.file.read_bytes(), args.rationale))))
    elif args.command == "reinstall-hooks":
        # 0105 point 2, an operator step: the state repository's hook, from the bytes of the active release.
        flow.repository.reinstall(*st.hook_files(state.release_view(), STATE_HOOK_IN_RELEASE))
        print(f"The state repository's hook is the active release's ({state.control.release[:16]}). A protected remote's hook is "
              "reinstalled by whoever administers that remote, from the same release.")
    elif args.command == "list":
        for request_hash in state.open_requests(now):
            info = state.history.requests[request_hash]
            print(canonical.short_code(request_hash), request_hash[:16], info["kind"], "WEAKENING" if info["weakening"] else "", info["mode"])
    elif args.command == "status":
        print(json.dumps({"release": state.control.release, "gate_set": state.gate_set, "tip": state.tip, "seed": state.seed,
                          "operators": [o.id for o in state.control.operators.operators],
                          "open_requests": [canonical.short_code(h) for h in state.open_requests(now)]}, indent=1))
    elif args.command == "show":
        print(rq.render(ap.load(flow, resolve(flow, args.request))))
    elif args.command == "confirm":
        request_hash = resolve(flow, args.request)
        result = confirm(flow, PROVIDERS[args.provider](args.key), args.operator, request_hash, args.state_dir)
        if result.get("ready"):
            ap.apply(flow, request_hash)
            ap.install(flow, GATE_STORE)
            print("Applied; the gate store is installed from the confirmed release.")
    elif args.command == "reject":
        ap.reject(flow, resolve(flow, args.request))
    elif args.command == "apply":
        ap.apply(flow, resolve(flow, args.request))
        ap.install(flow, GATE_STORE)
    elif args.command == "install":
        ap.install(flow, GATE_STORE)
    elif args.command == "health":
        for item in health.report(flow, now):
            print(f"{item['finding']}: {item['detail']}")
    elif args.command == "regression":
        entry = rb.report_regression(flow.ledger, flow.run, state.control.release, args.metric, args.baseline, args.observed)
        print(f"ledger entry {entry['seq']}")
    elif args.command == "rollback":
        after = rb.rollback(flow, flow.ledger, args.signal)
        ap.install(flow, GATE_STORE)
        print(f"rolled back to {after.control.release[:16]}")
    elif args.command == "revoke":
        print(canonical.short_code(ap.propose_change(flow, rq.KIND_REVOCATION, ap.revocation(args.release, args.reason))))
    elif args.command == "posthoc":
        print(json.dumps(posthoc.run(flow, resolve(flow, args.request), list(RUNTIMES), args.state_dir / "replay-cache"), indent=1)[:2000])
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (verifier.Refused, rq.RequestError, rb.RollbackRefused) as refused:
        sys.exit(f"refused: {refused}")
    except st.StateInvalid as invalid:
        sys.exit(f"{STATE_DOES_NOT_VERIFY}: {invalid}\n{WHAT_THEN}")
