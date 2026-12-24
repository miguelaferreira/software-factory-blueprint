"""OPERATOR STEP: read each spec and approve it with one touch per spec (0166). Nothing paid starts without all eight.

    python -m p2.approve --key <handle> --operator <id>      python -m p2.approve --dry-run
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from adapters.presence.interface import PresenceKey, PresenceUnavailable
from adapters.presence.secure_enclave import adapter as enclave
from p18 import canonical, sshsig
from p2 import repos, specs

APPROVALS = repos.STATE / "approvals"
SCHEMA = "factory.p2-spec-approval/1"
YES = "y"


class NotApproved(RuntimeError):
    """A spec has no valid approval by the operator's key over exactly these bytes and this plan."""


def message(spec: specs.Spec, operator: str, at: int) -> bytes:
    return canonical.encode({"schema": SCHEMA, "spec": spec.id, "spec_sha256": spec.sha256, "plan_sha256": specs.plan_sha256(specs.plan(spec)),
                             "operator": operator, "at": at})


def shown(spec: specs.Spec) -> str:
    lines = [f"{spec.id}: {spec.title}", f"  {spec.kind}, {spec.size}, risk {spec.risk}, repository {spec.repository}, ceiling ${spec.ceiling_usd}", f"  Why: {spec.why}"]
    lines += [f"  Starts after {' and '.join(spec.after)} has merged, so \"before\" and \"today\" mean the code with that change in it."] if spec.after else []
    lines.append("")
    for clause in spec.clauses:
        lines.append(f"  {clause['id']}. {clause['text']}")
        for example in clause["examples"]:
            lines += [f"      Given: {example['given']}", f"      Then:  {example['then']}"]
    lines += ["", "  Not part of it: " + " ".join(spec.out_of_scope), "  Tasks: " + ", ".join(f"{t.step} ({t.type})" for t in specs.plan(spec)),
              f"  spec {spec.sha256}"]
    return "\n".join(lines)


def store(spec: specs.Spec, operator: str, at: int, signature: str, folder: Path = APPROVALS) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{spec.id}.json").write_text(json.dumps({"operator": operator, "at": at, "signature": signature}, indent=1))


def verify(spec: specs.Spec, key_line: str, folder: Path = APPROVALS) -> dict:
    """The approval of a spec, checked against the key the operator names now; NotApproved with the reason otherwise."""
    try:
        kept = json.loads((folder / f"{spec.id}.json").read_text())
        sshsig.check(kept["signature"], message(spec, kept["operator"], kept["at"]), key_line, kept["operator"], user_verification=False)
    except (OSError, ValueError, KeyError, TypeError, sshsig.BadSignature) as exc:
        raise NotApproved(f"{spec.id}: {type(exc).__name__}: {exc}") from exc
    return {"spec": spec.id, "spec_sha256": spec.sha256, "operator": kept["operator"], "at": kept["at"]}


def verify_all(key_line: str, folder: Path = APPROVALS) -> list[dict]:
    return [verify(spec, key_line, folder) for spec in specs.load_all()]


def run(key: PresenceKey, operator: str, ask=input, folder: Path = APPROVALS) -> int:
    for spec in specs.load_all():
        try:
            verify(spec, key.public_key(), folder)
        except NotApproved:
            print("\n" + "-" * 100 + "\n" + shown(spec) + "\n")
            if ask("Approve this spec? Your touch signs its hash. [y/N] ").strip().lower() != YES:
                print("Not approved. Say what must change; nothing was signed for it. Specs approved so far are kept.")
                return 1
            at = int(time.time())
            store(spec, operator, at, key.sign(message(spec, operator, at), sshsig.NAMESPACE), folder)
            verify(spec, key.public_key(), folder)
        print(f"approved: {spec.id}")
    print("\nAll eight specs are approved. Next: make p2-pilot")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="p2-approve")
    parser.add_argument("--key", type=Path, help="the handle of your presence key (host/p18/create-presence-key.sh made it)")
    parser.add_argument("--operator", help="your id in the operator list")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.dry_run:
        for spec in specs.load_all():
            print("-" * 100 + "\n" + shown(spec) + "\n")
        print("dry run: eight specs, one touch each. Nothing was signed.")
        return 0
    if not args.key or not args.operator:
        parser.error("KEY=<handle> and OPERATOR=<id> are needed (or DRY=1)")
    try:
        return run(enclave.SecureEnclaveKey(args.key), args.operator)
    except PresenceUnavailable as exc:
        print(f"no signature: {exc}. What was approved before is kept; run it again to go on.")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
