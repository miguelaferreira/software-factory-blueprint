"""The merge function, and the signed merge it allows (0028, 0029).

`decide` is pure: a candidate's keys, an evidence record and the policy go in; yes or no, with the
reasons, comes out. It answers yes only if every gate the risk tier requires has exactly one
result, that result passed, and it carries all five keys of this candidate (0045). The tier is computed
here from the paths G0 found in the patch's result, never read from the record's own claim. Nothing
an agent emits is an input.

`create_merge` is the one place a merge commit is made: a signed task commit and a signed merge
commit on the base, with the tree G0 inspected. The key is the factory's merge identity, an ssh key of
its own, apart from the operator's manifest key, held by Z1 and never mounted into any cell.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from p14.gitutil import Scratch, clean_env
from p14.policy import Policy
from p14.results import INTEGRITY_TAMPERED, INTEGRITY_VERIFIED, PASS, Candidate, Finding, GateResult, Keys

GATE = "merge"
SCHEMA = 1
KEY_NAMES = ("patch_hash", "base", "gate_set", "scope", "environment")
INTEGRITY_GATES = ("G2", "G3")  # the gates whose result rests on collected test results (0051)
HEX40 = re.compile(r"[0-9a-f]{40}")
MERGE_KEY = "merge_ed25519"
MERGE_PRINCIPAL = "merge@factory"
AUTHOR = ("Factory Merge", "merge@factory.invalid")


@dataclass(frozen=True)
class Decision:
    merge: bool
    findings: list[Finding] = field(default_factory=list)


def _shaped(evidence: object) -> tuple[list[GateResult], list[str], str] | None:
    """The record's results, paths and tree if it has the shape the merge function reads, else None. Every value it
    later reads has the type it is read as, so `decide` cannot raise on a record that parses as JSON."""
    if not isinstance(evidence, dict):
        return None
    raw, touched, tree = evidence.get("results"), evidence.get("touched"), evidence.get("tree")
    if not isinstance(raw, list) or not isinstance(touched, list) or not isinstance(tree, str) \
            or not all(isinstance(t, str) for t in touched):
        return None
    for entry in raw:
        if not (isinstance(entry, dict) and isinstance(entry.get("keys"), dict) and isinstance(entry.get("details"), dict)
                and isinstance(entry.get("findings"), list) and all(isinstance(f, dict) for f in entry["findings"])
                and isinstance(entry.get("gate"), str) and isinstance(entry.get("result"), str)):
            return None
    try:
        return [GateResult.from_dict(r) for r in raw], touched, tree
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def decide(keys: Keys, evidence: dict, policy: Policy) -> Decision:
    """Total: whatever the record holds, the answer is a Decision."""
    if not isinstance(evidence, dict) or evidence.get("schema") != SCHEMA:
        return Decision(False, [Finding(GATE, "evidence-schema", "evidence", "unknown record schema")])
    shaped = _shaped(evidence)
    if shaped is None:
        return Decision(False, [Finding(GATE, "evidence-incomplete", "evidence", "the record lacks results, paths or tree, or has them in the wrong shape")])
    results, touched, tree = shaped
    why: list[Finding] = []

    def no(code: str, location: str, message: str) -> None:
        why.append(Finding(GATE, code, location, message))

    if not touched or not HEX40.fullmatch(tree):
        no("evidence-incomplete", "evidence", "no touched paths or no result tree")
    scope = evidence.get("scope")
    claimed_scope = scope.get("sha256") if isinstance(scope, dict) else None
    if claimed_scope != keys.scope:  # the record says which scope it was made under: the one being merged
        no("stale-result", "record:scope", "the record was made under another scope")
    tier = policy.tier_for(touched)
    if evidence.get("tier") not in (None, tier):
        no("tier-claim-mismatch", "tier", f"the record says {evidence['tier']}, the policy computes {tier} from the paths")
    required = policy.gates_for(tier)
    for gate in required:
        mine = [r for r in results if r.gate == gate]
        if len(mine) != 1:
            no("gate-missing" if not mine else "gate-duplicate", gate, f"{len(mine)} results for a required gate")
            continue
        got = mine[0]
        for name in KEY_NAMES:
            if getattr(got.keys, name) != getattr(keys, name):
                no("stale-result", f"{gate}:{name}", f"the result was made for another {name.replace('_', ' ')}")
        if got.result != PASS:
            no("gate-not-passed", gate, f"{gate} {got.result}")
        if gate == "G0" and got.details.get("tree") != tree:
            no("tree-mismatch", gate, "the tree G0 inspected is not the record's tree")
        if gate in INTEGRITY_GATES and got.details.get("integrity") != INTEGRITY_VERIFIED:
            no("integrity-not-verified", gate, f"a {gate} result counts only when its integrity is verified (0051)")
    for got in results:
        if got.details.get("integrity") == INTEGRITY_TAMPERED:  # required or not, for this candidate or not
            no("result-tampered", got.gate, "the record holds a result marked tampered")
    for got in results:  # a judge, or any gate the tier does not require, can still only block
        if got.gate not in required and got.keys == keys and got.result != PASS:
            no("gate-not-passed", got.gate, f"{got.gate} {got.result}")
    return Decision(not why, why)


# -- the merge identity and the signed commits ---------------------------------------------------------

def _ssh(*args: str, **kw) -> str:
    return subprocess.run(["ssh-keygen", *args], check=True, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                          env=clean_env(), timeout=30, **kw).stdout.strip()


class MergeIdentity:
    def __init__(self, key_dir: Path):
        self.private = Path(key_dir) / MERGE_KEY
        self.public = Path(key_dir) / f"{MERGE_KEY}.pub"
        self.allowed_signers = Path(key_dir) / "merge_allowed_signers"

    def ensure(self) -> "MergeIdentity":
        if not self.private.exists():
            self.private.parent.mkdir(parents=True, exist_ok=True)
            _ssh("-q", "-t", "ed25519", "-N", "", "-C", MERGE_PRINCIPAL, "-f", str(self.private))
        self.allowed_signers.write_text(f"{MERGE_PRINCIPAL} {self.public.read_text().strip()}\n")
        return self

    def fingerprint(self) -> str:
        return _ssh("-l", "-f", str(self.public)).split()[1]


def _signed(identity: MergeIdentity, scratch: Scratch, args: list[str], message: bytes) -> str:
    name, email = AUTHOR
    env = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}
    flags = ["-c", "gpg.format=ssh", "-c", f"user.signingkey={identity.private}"]
    return scratch.git([*flags, "commit-tree", "-S", *args], input=message, env=env).stdout.decode().strip()


def create_merge(scratch: Scratch, identity: MergeIdentity, candidate: Candidate, keys: Keys, tree: str,
                 evidence_sha256: str, task: str) -> str:
    """The signed merge commit of the candidate onto its base; both commits carry the same tree G0 inspected."""
    work = _signed(identity, scratch, [tree, "-p", candidate.base], candidate.message)
    trailers = (f"Merge task {task} after its gates passed\n\nFactory-Patch-Hash: {keys.patch_hash}\n"
                f"Factory-Base: {keys.base}\nFactory-Gate-Set: {keys.gate_set}\nFactory-Scope: {keys.scope}\n"
                f"Factory-Environment: {keys.environment}\nFactory-Evidence: {evidence_sha256}\n")
    return _signed(identity, scratch, [tree, "-p", candidate.base, "-p", work], trailers.encode())
