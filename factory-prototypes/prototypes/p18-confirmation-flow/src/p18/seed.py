"""The first commit of a factory state repository: what the operator makes by hand (0064 point 5, 0065 point 7).

    python -m p18.seed --operator miguel --name "..." --key ~/.ssh/factory_confirm_sk            # dry run: prints, writes nothing
    python -m p18.seed ... --commit                                                              # creates and protects it

The seed holds the operator list, the Red Zone list and the release in force that day (this checkout's tree), justified
as `seed`. Its hash is what every reader pins; the script prints it for the operator to write down outside the machine.
With `--supersedes` it is the new seed of the key-loss procedure: it names the tip it replaces and carries over the
release that was active there.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from p18 import canonical, policy, release, sshsig, verifier

RED_ZONES = Path(__file__).resolve().parents[2] / "state-seed" / "red-zones.json"
PROVIDER_SECURE_ENCLAVE, PROVIDER_FIDO2 = "secure-enclave", "fido2"
# Whether a provider's signatures carry the user-verification flag. A Secure Enclave key's do not (M1, 0073); a provider
# not named here is asked for it.
USER_VERIFICATION = {PROVIDER_SECURE_ENCLAVE: False, PROVIDER_FIDO2: True}
NO_ENROLMENT = ("this Secure Enclave key has no enrolment line that names it and says `bio` (0073 point 3). Run "
                "host/p18/create-presence-key.sh again: it writes the line for a key that exists and creates nothing new.")
SEED_SCHEMA = "factory.seed/1"
SEED_FILE = "seed.json"


def all_categories(red_zones: bytes) -> list[str]:
    zones = policy.RedZones.parse(red_zones)
    return sorted({c for _p, c in zones.categories} | {policy.CATEGORY_OPERATORS, policy.CATEGORY_RED_ZONES,
                                                       policy.CATEGORY_REVOCATION, policy.UNCATEGORISED})


def key_entry(public_key: str, provider: str, *, user_verification: bool, counter: str, enrolled: str, enrolled_by: str = "seed",
              status: str = policy.STATUS_ACTIVE) -> dict:
    return {"public_key": public_key, "provider": provider, "user_verification": user_verification, "counter": counter,
            "enrolled": enrolled, "enrolled_by": enrolled_by, "status": status}


def operators_file(operators: list[dict]) -> bytes:
    return (json.dumps({"schema": policy.OPERATORS_SCHEMA, "operators": operators}, indent=2, sort_keys=True) + "\n").encode()


def seed_files(tree: dict[str, bytes], operators: bytes, red_zones: bytes, *, supersedes: str = "", note: str = "") -> dict[str, bytes]:
    """Every file of a seed commit. The lists are parsed first: a seed with a key that carries no presence is refused."""
    policy.Operators.parse(operators)
    policy.RedZones.parse(red_zones)
    hashes = {name: canonical.sha256(data) for name, data in tree.items()}
    release_id = release.release_id(hashes)
    files = {f"releases/{release_id}/{name}": data for name, data in tree.items()}
    files[policy.OPERATORS_FILE] = operators
    files[policy.RED_ZONES_FILE] = red_zones
    files[verifier.ACTIVE_FILE] = verifier.active_record(release_id, release.gate_set_version(hashes, tree[release.HOST_TOOLS]), "seed", "", 0)
    if supersedes or note:
        files[SEED_FILE] = canonical.encode({"schema": SEED_SCHEMA, "supersedes": supersedes, "note": note})
    return files


def main(argv: list[str] | None = None) -> int:
    from adapters.state.local_bare.adapter import LocalBareState
    from p18 import build
    from p18.cli import KEY_DIR, PIN_FILE, REPOSITORY, STATE_DIR
    from p18.writer import StateWriter

    parser = argparse.ArgumentParser(prog="p18.seed")
    parser.add_argument("--state-dir", type=Path, default=STATE_DIR)
    parser.add_argument("--operator", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--key", type=Path, required=True, help="the key handle; its .pub is read")
    parser.add_argument("--provider", default=PROVIDER_SECURE_ENCLAVE)
    parser.add_argument("--counter", choices=policy.COUNTERS, default="none")
    parser.add_argument("--enrolled", required=True, help="today's date, YYYY-MM-DD")
    parser.add_argument("--supersedes", default="", help="key loss: the tip of the state this seed replaces")
    parser.add_argument("--note", default="")
    parser.add_argument("--commit", action="store_true", help="without it, nothing is written")
    args = parser.parse_args(argv)
    public = " ".join(Path(f"{args.key}.pub").read_text().split()[:2])
    fingerprint = sshsig.fingerprint(sshsig.public_key(public)[1])
    enrolment = ""
    if args.provider == PROVIDER_SECURE_ENCLAVE:
        from adapters.presence.secure_enclave import adapter as enclave
        enrolment = enclave.enrolment(args.key)
        if not enclave.protected(enrolment, fingerprint):
            sys.exit(NO_ENROLMENT)
    red_zones = RED_ZONES.read_bytes()
    entry = {"id": args.operator, "name": args.name, "categories": all_categories(red_zones),
             "keys": [key_entry(public, args.provider, user_verification=USER_VERIFICATION.get(args.provider, True), counter=args.counter,
                                enrolled=args.enrolled)]}
    tree = build.tree()
    files = seed_files(tree, operators_file([entry]), red_zones, supersedes=args.supersedes, note=args.note)
    active = verifier.parse_active(files[verifier.ACTIVE_FILE])
    print(f"operator:    {args.operator} ({args.name})")
    print(f"key:         {public.split()[0]} {fingerprint}")
    print("             compare this fingerprint with the one the key script printed when the key was made")
    if enrolment:
        print(f"enrolment:   {enrolment}\n             as the key script saved it; the verifier cannot see this (0073)")
    print(f"release:     {active['release']}\ngate set:    {active['gate_set']}\nfiles:       {len(files)}")
    if not args.commit:
        print("dry run: nothing written. Add --commit to create the state repository.")
        return 0
    repository_path = args.state_dir / REPOSITORY
    if repository_path.exists():
        sys.exit(f"{repository_path} exists: a state repository is seeded once. Key loss is host/operator-key-loss.md.")
    args.state_dir.mkdir(parents=True, exist_ok=True)
    repository = LocalBareState(repository_path).init()
    seed = repository.seed(files, f"Seed the factory state: operator {args.operator}")
    pin = repository.protect(seed, StateWriter(KEY_DIR).ensure().allowed_signers)
    (args.state_dir / PIN_FILE).write_text(json.dumps({"repository": pin.repository, "seed": pin.seed}, indent=1) + "\n")
    print(f"seed commit: {seed}\nWrite the seed commit down outside this machine. Every reader pins it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
