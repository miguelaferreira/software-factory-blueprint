"""The gate runner end to end: evaluate a candidate, record the evidence, merge if the function says yes.

Cheapest gate first, stopping at the first that does not pass: G0 (admission, in process), then the gates the
risk tier requires. Every result is written to the ledger and to an evidence record under its three
keys. `integrate` recomputes the keys from the candidate's bytes as they are now, asks the merge
function, and only on yes creates the signed merge and pushes it to the remote, which decides again.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from adapters.remote.interface import GitRemote
from adapters.sandbox.interface import SandboxRuntime
from adapters.static_analysis.interface import StaticAnalyzer
from factory import events as ev
from factory.ledger import Ledger
from p14 import g0, g1, g2, merge
from p14.gitutil import GitError, git, scratch
from p14.merge import Decision, MergeIdentity
from p14.results import FAIL, Candidate, Finding, GateResult, Keys, Scope
from p14.store import GateStore

G0, G1, G2 = "G0", "G1", "G2"


@dataclass
class GateEnv:
    runtime: SandboxRuntime
    gate_image: str
    store: GateStore
    analyzer: StaticAnalyzer
    repo: Path  # the gate runner's own bare clone of the remote; patches are applied in front of it, never in it
    remote: GitRemote
    identity: MergeIdentity
    ledger: Ledger
    state_dir: Path
    run: str
    branch: str = "main"

    def sync(self) -> None:
        """Bring the gate repository level with the remote's protected branch."""
        git(["fetch", "--quiet", self.remote.url, f"+refs/heads/{self.branch}:refs/heads/{self.branch}"],
            env={"GIT_DIR": str(self.repo)})

    def log(self, kind: str, **data) -> None:
        self.ledger.append(run=self.run, source=ev.SOURCE_GATE_RUNNER, kind=kind, **data)


@dataclass
class Evaluation:
    keys: Keys
    results: list[GateResult]
    evidence_path: Path
    evidence_sha256: str
    tier: str
    touched: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(r.result == "pass" for r in self.results)

    @property
    def failed_gate(self) -> str:
        return next((r.gate for r in self.results if r.result != "pass"), "")

    def report(self, task: str) -> dict:
        """The structured rejection report: which gate, where, and why."""
        findings = [f for r in self.results for f in r.findings]
        return {"task": task, "gate": self.failed_gate, "keys": self.keys.__dict__,
                "findings": [f.__dict__ for f in findings]}


def evaluate(env: GateEnv, candidate: Candidate, scope: Scope, name: str) -> Evaluation:
    policy = env.store.policy
    keys = candidate.keys(env.store.gate_set_version(), scope)
    results: list[GateResult] = []
    tier, touched, tree = "code", [], ""
    work = env.state_dir / "work" / f"{name}-{keys.patch_hash[:12]}"
    try:
        with scratch(env.repo) as sc:
            first = g0.admit(candidate, scope, policy, sc, keys, env.store.shadow_rules(scope.repository))
            results.append(first)
            touched, tree = first.details.get("touched", []), first.details.get("tree", "")
            if first.result == "pass":
                tier = policy.tier_for(touched)
                entries = sc.entries(first.details["base_tree"], tree)
                sc.export(tree, work)
                mismatch = sc.verify_export(tree, work)  # 0037: the files G1 and G2 see are the tree G0 judged
                for gate in policy.gates_for(tier):
                    if mismatch and gate in (G1, G2):
                        results.append(GateResult(gate, FAIL, keys, [Finding(gate, "export-mismatch", "tree",
                                       "the exported files differ from the gated tree: " + "; ".join(mismatch[:5]))]))
                    elif gate == G1:
                        results.append(g1.check(env.runtime, env.gate_image, env.analyzer, policy, sc, entries, tree, work,
                                                env.store.root, keys))
                    elif gate == G2:
                        results.append(g2.check(env.runtime, env.gate_image, env.analyzer, policy,
                                                env.store.test_command(scope.repository), work, keys))
                    if results[-1].result != "pass":
                        break
    finally:
        shutil.rmtree(work, ignore_errors=True)
    record = {"schema": merge.SCHEMA, "keys": keys.__dict__, "tier": tier, "tree": tree, "touched": touched,
              "scope": {"task": scope.task, "task_type": scope.task_type, "sha256": scope.sha256()},
              "results": [r.to_dict() for r in results]}
    body = json.dumps(record, indent=2, sort_keys=True).encode()
    digest = hashlib.sha256(body).hexdigest()
    path = env.state_dir / "evidence" / f"{keys.patch_hash[:16]}-{keys.base[:12]}-{digest[:12]}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    for result in results:
        env.log(ev.KIND_GATE_RESULT, gate=result.gate, result=result.result, patch_hash=keys.patch_hash, base=keys.base,
                gate_set=keys.gate_set, scope=keys.scope, findings=len(result.findings), duration_s=result.duration_s,
                evidence=str(path.name), evidence_sha256=digest, task=scope.task)
    return Evaluation(keys, results, path, digest, tier, touched)


@dataclass
class Outcome:
    merged: bool
    decision: Decision
    commit: str = ""
    message: str = ""

    def report(self, task: str) -> dict:
        return {"task": task, "gate": merge.GATE, "findings": [f.__dict__ for f in self.decision.findings],
                "remote": self.message}


def integrate(env: GateEnv, candidate: Candidate, scope: Scope, evidence_path: Path) -> Outcome:
    """Merge if, and only if, the merge function says yes for the candidate's bytes as they are now."""
    keys = candidate.keys(env.store.gate_set_version(), scope)  # recomputed: an edit, a rebase, a new gate set or another scope changes it
    body = evidence_path.read_bytes()
    digest = hashlib.sha256(body).hexdigest()
    # A record is only as good as the ledger's memory of it: the gate runner logged this hash when it wrote it.
    logged = {e["data"].get("evidence_sha256") for e in env.ledger.events(run=env.run, kind=ev.KIND_GATE_RESULT)}
    decision = merge.decide(keys, json.loads(body), env.store.policy) if digest in logged else \
        Decision(False, [Finding(merge.GATE, "evidence-not-in-ledger", str(evidence_path.name),
                                 "no gate result in the ledger carries this record's hash")])
    env.log(ev.KIND_MERGE_DECISION, merge=decision.merge, patch_hash=keys.patch_hash, base=keys.base,
            gate_set=keys.gate_set, scope=keys.scope, reasons=[f.__dict__ for f in decision.findings], evidence_sha256=digest, task=scope.task)
    if not decision.merge:
        return Outcome(False, decision)
    try:
        with scratch(env.repo) as sc:
            tree = sc.apply(candidate.base, candidate.patch)
            if tree != json.loads(body)["tree"]:
                bad = Finding(merge.GATE, "tree-mismatch", "patch", "the patch no longer gives the tree that was gated")
                return Outcome(False, Decision(False, [bad]))
            commit = merge.create_merge(sc, env.identity, candidate, keys, tree, digest, scope.task)
            accepted, message = env.remote.push(sc, commit, env.branch)
    except GitError as exc:
        return Outcome(False, Decision(False, [Finding(merge.GATE, "merge-failed", "merge", str(exc)[:300])]))
    env.log(ev.KIND_MERGE_PUSHED, accepted=accepted, commit=commit, message=message[:300], task=scope.task)
    if not accepted:
        return Outcome(False, Decision(False, [Finding(merge.GATE, "remote-refused", env.remote.url, message[:300])]),
                       commit, message)
    return Outcome(True, decision, commit, message)
