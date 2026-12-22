"""The gate runner end to end: evaluate a candidate, record the evidence, merge if the function says yes.

Cheapest gate first, stopping at the first that does not pass: the lock file is validated and the dependency
environment resolved (0044), then G0 (admission, in process), then the gates the risk tier requires: G1, G2 and, since
P15, G3. Before any of it, the runner checks that the installed gate store and its own code hash to the gate set of the
active confirmed release (P18, 0094); if they do not, no gate gives a result. Every result is written to the ledger and
to an evidence record under its five keys (0045). `integrate`
recomputes the keys from the candidate's bytes and the environment as they are now, asks the merge function, and only
on yes creates the signed merge and pushes it to the remote, which decides again.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from adapters.environment.interface import ENV_MOUNT, TOOLS_MOUNT
from adapters.remote.interface import GitRemote
from adapters.sandbox.interface import Mount, SandboxRuntime
from factory import events as ev
from factory.ledger import Ledger
from p14 import g0, g1, g2, merge
from p14.gitutil import GitError, Scratch, git, scratch
from p14.merge import Decision, MergeIdentity
from p14.results import FAIL, MISSING, NO_ENVIRONMENT, Candidate, Finding, GateResult, Keys, Scope
from p14.store import ROOT, GateStore
from p18.active import NOT_CONFIRMED, StateStore
from p15 import baseline, envs, g3
from p15.ecosystems import ECOSYSTEMS, Ecosystem
from p15.suite import Suite

G0, G1, G2, G3, ENVIRONMENT = "G0", "G1", "G2", "G3", envs.GATE
RELEASE = "release"  # the finding's gate when the start check fails: no gate ran
SHARED_STATE = ROOT / ".factory"


@dataclass
class GateEnv:
    runtime: SandboxRuntime
    gate_image: str
    store: GateStore
    repo: Path  # the gate runner's own bare clone of the remote; patches are applied in front of it, never in it
    remote: GitRemote
    identity: MergeIdentity
    ledger: Ledger
    state_dir: Path
    run: str
    branch: str = "main"
    environments: envs.Environments | None = None  # shared by every case of a session: the cache is keyed by content
    cache_dir: Path | None = None  # base runs (0049), keyed by tree, gate set and environment
    confirmed: StateStore = field(init=False)  # the factory state the remote enforces; never a parameter (0094 point 5)

    def __post_init__(self) -> None:
        self.confirmed = StateStore.from_remote(self.remote, self.state_dir)
        if self.environments is None:
            self.environments = envs.Environments(self.runtime, self.gate_image, SHARED_STATE / "environments")
        self.cache_dir = self.cache_dir or SHARED_STATE / "base-runs"

    def sync(self) -> None:
        """Bring the gate repository level with the remote's protected branch."""
        git(["fetch", "--quiet", self.remote.url, f"+refs/heads/{self.branch}:refs/heads/{self.branch}"],
            env={"GIT_DIR": str(self.repo)})

    def log(self, kind: str, **data) -> None:
        self.ledger.append(run=self.run, source=ev.SOURCE_GATE_RUNNER, kind=kind, **data)

    def ecosystem(self, repository: str) -> Ecosystem:
        return ECOSYSTEMS[self.store.ecosystem(repository)]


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

    def result(self, gate: str) -> GateResult | None:
        return next((r for r in self.results if r.gate == gate), None)

    def report(self, task: str) -> dict:
        """The structured rejection report: which gate, where, and why."""
        findings = [f for r in self.results for f in r.findings]
        return {"task": task, "gate": self.failed_gate, "keys": self.keys.__dict__,
                "findings": [f.__dict__ for f in findings]}


@dataclass
class Resolved:
    """The environment of one tree (0044): the repository's own, the tools', what the lock was refused for, or why
    the build failed."""

    repository: envs.Environment | None = None
    tools: envs.Environment | None = None
    lock_findings: list[Finding] = field(default_factory=list)
    lock_path: str = ""
    lock_changed: bool = False
    error: str = ""

    @property
    def key(self) -> str:
        return envs.combined_key(self.repository, self.tools)


def lock_texts(env: GateEnv, repository: str, files: dict[str, str]) -> tuple[str, str, str]:
    entry = env.store.repository(repository)
    return entry["lock"], files.get(entry["lock"], ""), files.get(entry.get("manifest", ""), "")


def resolve(env: GateEnv, eco: Ecosystem, repository: str, files: dict[str, str], *, build: bool = True) -> Resolved:
    """Validate the tree's lock in Z1 and, if it may be built, get its environment and the tools'. Nothing is fetched
    for a lock that is refused."""
    found = Resolved()
    found.lock_path, lock, manifest = lock_texts(env, repository, files)
    found.lock_findings = [Finding(G0, code, found.lock_path, message[:300])
                           for code, message in eco.builder.validate(lock, manifest, env.store.allowlist(repository))]
    if found.lock_findings:
        return found
    env.environments.log = env.log
    try:
        tool_lock, tool_manifest, tool_allow = env.store.tools(eco.name)
        refused = eco.builder.validate(tool_lock, tool_manifest, tool_allow)
        if refused:
            raise envs.BuildFailed(f"the factory's own tool lock is refused: {refused[:2]}")
        found.tools = env.environments.resolve(eco.tools_name, eco.builder, tool_lock, tool_manifest, build=build)
        found.repository = env.environments.resolve(repository, eco.builder, lock, manifest, build=build)
    except envs.BuildFailed as exc:
        found.error = str(exc)[-400:]
    return found


def evaluate(env: GateEnv, candidate: Candidate, scope: Scope, name: str) -> Evaluation:
    began = time.monotonic()
    policy = env.store.policy
    eco = env.ecosystem(scope.repository)
    gate_set = env.store.gate_set_version()
    results: list[GateResult] = []
    tier, touched, tree = "code", [], ""
    resolved = Resolved()
    unconfirmed = env.confirmed.problem(gate_set)
    if unconfirmed:  # 0094 point 3: no gate runs, and no gate gives a result, under a gate set nobody confirmed
        keys = candidate.keys(gate_set, scope)
        env.log(ev.KIND_GATE_SET_NOT_CONFIRMED, gate_set=gate_set, reason=unconfirmed[:300], task=scope.task)
        results.append(GateResult(G0, MISSING, keys, [Finding(RELEASE, NOT_CONFIRMED, "factory state", unconfirmed[:300])]))
        return _recorded(env, scope, keys, tier, tree, touched, resolved, results)
    work = env.state_dir / "work" / f"{name}-{hashlib.sha256(candidate.patch + candidate.message).hexdigest()[:12]}"
    try:
        with scratch(env.repo) as sc:
            try:
                base_tree = sc.tree_of(candidate.base)
                base_files = baseline.tree_files(sc, base_tree)
                files = baseline.tree_files(sc, sc.apply(candidate.base, candidate.patch))
            except (GitError, UnicodeError):
                base_files, files = {}, None  # G0 says why, with no environment
            first = None
            if files is not None:
                resolved = resolve(env, eco, scope.repository, files, build=False)
                changed_lock = lock_texts(env, scope.repository, files) != lock_texts(env, scope.repository, base_files)
                if not resolved.lock_findings and (resolved.repository is None or resolved.tools is None):
                    if changed_lock:  # 0044: nothing is fetched for a patch G0 would refuse anyway
                        base_env = resolve(env, eco, scope.repository, base_files, build=False).repository
                        shadow = env.store.shadow_rules(scope.repository, base_env.modules if base_env else ())
                        first = g0.admit(candidate, scope, policy, sc, candidate.keys(gate_set, scope), shadow)
                    if first is None or first.result == "pass":
                        first = None
                        resolved = resolve(env, eco, scope.repository, files)
            keys = candidate.keys(gate_set, scope, resolved.key)
            if first is None:
                modules = resolved.repository.modules if resolved.repository else ()
                first = g0.admit(candidate, scope, policy, sc, keys, env.store.shadow_rules(scope.repository, modules),
                                 resolved.lock_findings)
            results.append(first)
            touched, tree = first.details.get("touched", []), first.details.get("tree", "")
            if first.result == "pass" and resolved.error:
                results.append(GateResult(ENVIRONMENT, FAIL, keys, [Finding(ENVIRONMENT, "environment-build-failed",
                                          resolved.lock_path, resolved.error)]))
            elif first.result == "pass":
                tier = policy.tier_for(touched)
                entries = sc.entries(first.details["base_tree"], tree)
                sc.export(tree, work)
                mismatch = sc.verify_export(tree, work)  # 0037: the files G1 to G3 see are the tree G0 judged
                suite: Suite | None = None
                try:
                    suite = Suite(env.runtime, env.gate_image, eco, policy, envs.mounts(resolved.repository, eco.builder, ENV_MOUNT))
                except envs.MountRefused as exc:  # 0056: no result from an environment that could point a mount elsewhere
                    results.append(GateResult(ENVIRONMENT, MISSING, keys, [Finding(ENVIRONMENT, envs.MOUNT_NOT_A_DIRECTORY,
                                              resolved.lock_path, str(exc)[:300])]))
                tests = suite.tests_of(files) if suite else {}
                base = collected = None
                for gate in policy.gates_for(tier) if suite else []:
                    if gate == G0:
                        continue
                    if mismatch:
                        results.append(GateResult(gate, FAIL, keys, [Finding(gate, "export-mismatch", "tree",
                                       "the exported files differ from the gated tree: " + "; ".join(mismatch[:5]))]))
                    elif gate == G1:
                        tools = [Mount(str(resolved.tools.root), TOOLS_MOUNT, read_only=True), *suite.mounts]
                        base_side = _base_side(env, eco, policy, sc, first.details["base_tree"], gate_set, keys, tools)
                        results.append(g1.check(env.runtime, env.gate_image, eco.analyzer, policy, sc, entries, tree, work,
                                                env.store.root, keys, tools, base_side))
                    elif gate == G2:
                        try:
                            base = baseline.base_run(suite, sc, first.details["base_tree"], env.cache_dir, gate_set, keys.environment,
                                                     env.state_dir / "work")
                            if not base.cached:
                                env.log(ev.KIND_BASE_RUN, base=candidate.base, tree=base.tree, wall_s=base.wall_s, tests=len(base.outcomes),
                                        not_passing=sorted(i for i, o in base.outcomes.items() if o != "pass")[:20])
                        except baseline.BaseNotVerified as exc:
                            results.append(GateResult(G2, MISSING, keys, [Finding(G2, "base-run-not-verified", "base", str(exc)[:300])],
                                                      {"integrity": "unverified"}))
                        else:
                            # 0060: the base-side lines the patch changes, and the base's coverage per test file
                            touched_lines = {p: baseline.touched_lines(base_files[p], files.get(p, "")) for p in sorted(touched)
                                             if p in base_files and eco.mutator.is_source(p) and files.get(p) != base_files[p]}
                            result, collected = g2.check(suite, work, tests, keys, base=base, log=env.log, task=scope.task,
                                                         red_first=policy.tests_rule(scope.task_type) == g3.RED_FIRST,
                                                         repository=scope.repository,
                                                         tests_from=g3.recorded_red_tests(env.state_dir, scope.tests_from),
                                                         exceptions=env.store.network_exceptions(scope.repository),
                                                         touched=touched_lines,
                                                         base_coverage=lambda: baseline.base_run(
                                                             suite, sc, first.details["base_tree"], env.cache_dir, gate_set,
                                                             keys.environment, env.state_dir / "work", coverage=True))
                            results.append(result)
                    elif gate == G3:
                        rules = policy.data["g3"]
                        budget = max(30.0, min(rules["mutation"]["budget_s"], rules["total_budget_s"] - (time.monotonic() - began)))
                        sources = [g3.Source(p, base_files.get(p, ""), files[p]) for p in sorted(touched)
                                   if p in files and eco.mutator.is_source(p) and files[p] != base_files.get(p)]
                        results.append(g3.check(
                            suite, work, keys, scope, policy, collected, tests, base, sources,
                            {p: t for p, t in base_files.items() if eco.mutator.is_source(p)}, state_dir=env.state_dir,
                            budget_s=budget, log=env.log, touched=touched,
                            base_coverage=lambda: baseline.base_run(suite, sc, first.details["base_tree"], env.cache_dir, gate_set,
                                                                    keys.environment, env.state_dir / "work", coverage=True)))
                    if results[-1].result != "pass":
                        break
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return _recorded(env, scope, keys, tier, tree, touched, resolved, results)


def _base_side(env: GateEnv, eco: Ecosystem, policy, sc: Scratch, base_tree: str, gate_set: str, keys: Keys, tools: list[Mount]) -> g1.BaseSide:
    """The base G1 compares a change with (0162): its source files now, its findings only if the change has any."""
    files = sorted(p.decode() for p in sc.paths(base_tree) if eco.analyzer.is_source(p.decode("utf-8", "replace")))
    name = hashlib.sha256(f"{base_tree}\0{gate_set}\0{keys.environment}".encode()).hexdigest()

    def findings() -> list[g1.RawFinding]:
        work = env.state_dir / "work" / f"g1-base-{base_tree[:12]}-{secrets.token_hex(4)}"
        try:
            sc.export(base_tree, work)
            return g1.base_findings(env.runtime, env.gate_image, eco.analyzer, policy, files, work, env.store.root, tools,
                                    env.cache_dir / f"g1-{name}.json")
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return g1.BaseSide(frozenset(files), findings)


def _recorded(env: GateEnv, scope: Scope, keys: Keys, tier: str, tree: str, touched: list[str], resolved: Resolved,
              results: list[GateResult]) -> Evaluation:
    """Write the evidence record and the ledger entries of one evaluation."""
    record = {"schema": merge.SCHEMA, "keys": keys.__dict__, "tier": tier, "tree": tree, "touched": touched,
              "scope": {"task": scope.task, "task_type": scope.task_type, "sha256": scope.sha256(), "repository": scope.repository,
                        "tests_from": scope.tests_from, "spec": scope.spec, "plan": scope.plan, "clauses": list(scope.clauses),
                        "risk": scope.risk, "budget_usd": scope.budget_usd, "model": scope.model},
              "environment": {"key": keys.environment,
                              "repository": resolved.repository.digest if resolved.repository else "",
                              "tools": resolved.tools.digest if resolved.tools else ""},
              "results": [r.to_dict() for r in results]}
    body = json.dumps(record, indent=2, sort_keys=True).encode()
    digest = hashlib.sha256(body).hexdigest()
    path = env.state_dir / "evidence" / f"{keys.patch_hash[:16]}-{keys.base[:12]}-{digest[:12]}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    for result in results:
        env.log(ev.KIND_GATE_RESULT, gate=result.gate, result=result.result, patch_hash=keys.patch_hash, base=keys.base,
                gate_set=keys.gate_set, scope=keys.scope, environment=keys.environment, findings=len(result.findings),
                duration_s=result.duration_s, evidence=str(path.name), evidence_sha256=digest, task=scope.task,
                integrity=result.details.get("integrity", ""))
    return Evaluation(keys, results, path, digest, tier, touched)


def current_keys(env: GateEnv, candidate: Candidate, scope: Scope) -> Keys:
    """The candidate's five keys as they are now. The environment is the one Z1 holds, checked against its digest;
    nothing is built at merge time, so a missing or damaged environment gives a key no result carries (0045)."""
    key = NO_ENVIRONMENT
    try:
        with scratch(env.repo) as sc:
            files = baseline.tree_files(sc, sc.apply(candidate.base, candidate.patch))
        resolved = resolve(env, env.ecosystem(scope.repository), scope.repository, files, build=False)
        key = NO_ENVIRONMENT if resolved.lock_findings else resolved.key
    except (GitError, UnicodeError, KeyError):
        pass
    return candidate.keys(env.store.gate_set_version(), scope, key)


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
    keys = current_keys(env, candidate, scope)  # recomputed: an edit, a rebase, a new gate set, another scope or environment changes it
    body = evidence_path.read_bytes()
    digest = hashlib.sha256(body).hexdigest()
    unconfirmed = env.confirmed.problem(keys.gate_set)  # 0094 point 3, again: the state may have moved since the gates ran
    if unconfirmed:
        env.log(ev.KIND_GATE_SET_NOT_CONFIRMED, gate_set=keys.gate_set, reason=unconfirmed[:300], task=scope.task)
        return Outcome(False, Decision(False, [Finding(merge.GATE, NOT_CONFIRMED, "factory state", unconfirmed[:300])]))
    # A record is only as good as the ledger's memory of it: the gate runner logged this hash when it wrote it.
    logged = {e["data"].get("evidence_sha256") for e in env.ledger.events(run=env.run, kind=ev.KIND_GATE_RESULT)}
    decision = merge.decide(keys, json.loads(body), env.store.policy) if digest in logged else \
        Decision(False, [Finding(merge.GATE, "evidence-not-in-ledger", str(evidence_path.name),
                                 "no gate result in the ledger carries this record's hash")])
    env.log(ev.KIND_MERGE_DECISION, merge=decision.merge, patch_hash=keys.patch_hash, base=keys.base,
            gate_set=keys.gate_set, scope=keys.scope, environment=keys.environment, reasons=[f.__dict__ for f in decision.findings], evidence_sha256=digest, task=scope.task)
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
    record = json.loads(body)
    red = next((r["details"].get("red_on_base", []) for r in record["results"] if r["gate"] == G3), [])
    if red and env.store.policy.tests_rule(scope.task_type) == g3.RED_FIRST:  # 0049: what the feature must turn green
        g3.record_red_tests(env.state_dir, scope.task, scope.repository, red)
        env.log(ev.KIND_RED_TESTS_MERGED, task=scope.task, repository=scope.repository, tests=red, commit=commit)
    return Outcome(True, decision, commit, message)
