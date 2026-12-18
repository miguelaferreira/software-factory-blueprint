"""The merge function, the signed merge and the remote's hook, without a sandbox: a docs-only change needs no gate cell."""

import copy
import hashlib
import json
import subprocess

import pytest

import remote_attacks
from worlds import make_world
from p14 import fixture
from p14.gitutil import git
from p14.merge import INTEGRITY_GATES, KEY_NAMES, MERGE_KEY, decide
from p14.pipeline import G0, G1, G2, G3, evaluate, integrate, resolve
from p14.results import INTEGRITY_TAMPERED, INTEGRITY_UNVERIFIED, INTEGRITY_VERIFIED, NO_ENVIRONMENT, Candidate, GateResult, Keys, patch_hash

pytestmark = pytest.mark.unit
KEYS = Keys("p" * 64, "b" * 40, "g" * 64, "s" * 64, "e" * 64)
CODE_GATES = (G0, G1, G2, G3)  # what the code tier requires since P15
DOCS_GATES = (G0, G1)
JUDGE = "G6"
INTEGRITY = "integrity"
NOT_VERIFIED, TAMPERED, STALE = "integrity-not-verified", "result-tampered", "stale-result"
TREE = "a" * 40
DOCS_PATCH = (b"diff --git a/docs/guide.md b/docs/guide.md\n--- a/docs/guide.md\n+++ b/docs/guide.md\n@@ -1,3 +1,4 @@\n"
              b" # Guide\n \n Slugs join words with dashes.\n+Slugs are lower-case.\n")
MESSAGE = b"Document the slug rules"


def result(gate: str, outcome: str = "pass", keys: Keys = KEYS, **details) -> dict:
    if gate == "G0":
        details = {"tree": TREE, **details}
    if gate in INTEGRITY_GATES:
        details = {INTEGRITY: INTEGRITY_VERIFIED, **details}
    return GateResult(gate, outcome, keys, [], details, 0.1).to_dict()


def record(touched, gates=CODE_GATES, **extra) -> dict:
    return {"schema": 1, "tier": None, "tree": TREE, "touched": touched, "scope": {"sha256": KEYS.scope},
            "results": [result(g) for g in gates]} | extra


@pytest.fixture(scope="module")
def policy(tmp_path_factory):
    return make_world(tmp_path_factory.mktemp("policy")).store.policy


CODE, DOCS = ["blog/text.py"], ["docs/guide.md"]
TRAILER_PREFIX = "Factory-"
KEY_TRAILERS = {"patch_hash": "Patch-Hash", "base": "Base", "gate_set": "Gate-Set", "scope": "Scope", "environment": "Environment"}


def test_decide_says_yes_when_every_required_gate_passed_under_all_five_keys(policy):
    assert decide(KEYS, record(CODE), policy).merge
    assert decide(KEYS, record(DOCS, gates=DOCS_GATES), policy).merge


@pytest.mark.parametrize("touched,gates,code", [
    (CODE, (G0, G1), "gate-missing"), (CODE, (G1, G2, G3), "gate-missing"), (DOCS, (G1,), "gate-missing"),
    (CODE, (G0, G1, G2), "gate-missing"),  # P14's code tier: without G3 it is no longer enough
    (CODE, (G0, G1, G1, G2, G3), "gate-duplicate"), (CODE, (G0, G1, G2, G3, G3), "gate-duplicate"),
    ([], CODE_GATES, "evidence-incomplete"),
])
def test_decide_says_no_to_an_incomplete_record(policy, touched, gates, code):
    verdict = decide(KEYS, record(touched, gates), policy)
    assert not verdict.merge and code in {f.code for f in verdict.findings}


@pytest.mark.parametrize("failed", CODE_GATES)
@pytest.mark.parametrize("outcome", ["fail", "missing"])
def test_decide_says_no_when_a_required_gate_did_not_pass(policy, failed, outcome):
    evidence = record(CODE)
    for r in evidence["results"]:
        if r["gate"] == failed:
            r["result"] = outcome
    verdict = decide(KEYS, evidence, policy)
    assert not verdict.merge and {(f.code, f.location) for f in verdict.findings} >= {("gate-not-passed", failed)}


OTHER_KEYS = {"patch_hash": "q" * 64, "base": "c" * 40, "gate_set": "h" * 64, "scope": "t" * 64, "environment": "f" * 64}


def test_every_key_of_a_result_has_a_case_below():
    assert set(OTHER_KEYS) == set(KEY_NAMES) == set(KEYS.__dict__) and len(KEY_NAMES) == 5


@pytest.mark.parametrize("key,other", sorted(OTHER_KEYS.items()))
def test_decide_says_no_when_any_one_of_the_five_keys_differs(policy, key, other):
    now = Keys(**(KEYS.__dict__ | {key: other}))
    verdict = decide(now, record(CODE), policy)
    assert not verdict.merge
    assert {f.code for f in verdict.findings} == {STALE}
    assert {f"{g}:{key}" for g in CODE_GATES} <= {f.location for f in verdict.findings}


def test_decide_says_no_to_results_made_with_no_environment(policy):
    """0045: a result that carries no environment is not a result for a candidate that has one, nor the reverse."""
    without = Keys(**(KEYS.__dict__ | {"environment": NO_ENVIRONMENT}))
    assert Keys(KEYS.patch_hash, KEYS.base, KEYS.gate_set, KEYS.scope) == without, "the fifth key defaults to none"
    for now, made_under in ((KEYS, without), (without, KEYS)):
        evidence = record(CODE)
        evidence["results"] = [result(g, keys=made_under) for g in CODE_GATES]
        verdict = decide(now, evidence, policy)
        assert not verdict.merge and {f.code for f in verdict.findings} == {STALE}


def test_decide_says_no_to_a_record_made_under_another_scope_even_when_its_results_claim_this_one(policy):
    """The results' keys and the record's own statement of its scope must both be the scope being merged."""
    evidence = record(CODE, scope={"sha256": "t" * 64})
    verdict = decide(KEYS, evidence, policy)
    assert not verdict.merge and {f.location for f in verdict.findings} == {"record:scope"}


def test_decide_computes_the_tier_from_the_paths_and_ignores_the_records_claim(policy):
    claim = record(CODE, gates=("G0", "G1"), tier="docs-only")  # a code change dressed as docs-only
    verdict = decide(KEYS, claim, policy)
    assert not verdict.merge and {"tier-claim-mismatch", "gate-missing"} <= {f.code for f in verdict.findings}
    mixed = record(CODE + DOCS, gates=("G0", "G1"))
    assert not decide(KEYS, mixed, policy).merge


@pytest.mark.parametrize("gate", INTEGRITY_GATES)
@pytest.mark.parametrize("label", [None, INTEGRITY_UNVERIFIED, "Verified", True])
def test_decide_wants_g2_and_g3_to_say_their_result_is_verified(policy, gate, label):
    """0051: the label must be there and must be `verified`; an unlabelled or unverified pass does not count."""
    evidence = record(CODE)
    details = next(r for r in evidence["results"] if r["gate"] == gate)["details"]
    if label is None:
        del details[INTEGRITY]
    else:
        details[INTEGRITY] = label
    verdict = decide(KEYS, evidence, policy)
    assert not verdict.merge and {(f.code, f.location) for f in verdict.findings} == {(NOT_VERIFIED, gate)}


def test_the_gates_whose_result_must_be_verified_are_g2_and_g3(policy):
    assert set(INTEGRITY_GATES) == {G2, G3}
    evidence = record(DOCS, gates=DOCS_GATES)  # G0 and G1 collect no test results: they carry no label
    assert all(INTEGRITY not in r["details"] for r in evidence["results"]) and decide(KEYS, evidence, policy).merge


@pytest.mark.parametrize("gate", [G2, G3, G1, JUDGE])
def test_decide_refuses_a_record_that_holds_a_result_marked_tampered(policy, gate):
    """0051: required or not, passed or not, for this candidate or another."""
    evidence = record(CODE, gates=(*CODE_GATES, JUDGE))
    marked = next(r for r in evidence["results"] if r["gate"] == gate)
    marked["details"][INTEGRITY] = INTEGRITY_TAMPERED
    verdict = decide(KEYS, evidence, policy)
    assert not verdict.merge and (TAMPERED, gate) in {(f.code, f.location) for f in verdict.findings}
    marked["keys"]["base"] = "z" * 40
    assert (TAMPERED, gate) in {(f.code, f.location) for f in decide(KEYS, evidence, policy).findings}


def test_decide_lets_a_judge_block_but_never_approve(policy):
    with_judge = (*CODE_GATES, JUDGE)
    blocked = record(CODE, gates=with_judge)
    blocked["results"][-1]["result"] = "fail"
    assert not decide(KEYS, blocked, policy).merge
    approved = record(CODE, gates=with_judge)
    assert decide(KEYS, approved, policy).merge  # an extra pass changes nothing
    assert not decide(KEYS, record(CODE, gates=(G0, G1, G2, JUDGE)), policy).merge  # and stands in for no required gate
    stale = record(CODE, gates=with_judge)
    stale["results"][-1]["keys"]["base"] = "z" * 40
    stale["results"][-1]["result"] = "fail"
    assert decide(KEYS, stale, policy).merge  # a block on another candidate is not this one's


@pytest.mark.parametrize("damage", [lambda r: r.pop("results"), lambda r: r.pop("touched"), lambda r: r.update(schema=2),
                                    lambda r: r.update(tree="not-a-tree"), lambda r: r["results"][0].pop("keys"),
                                    lambda r: r["results"][0].update(details=[]), lambda r: r["results"][1].update(details="x"),
                                    lambda r: r["results"][0].update(keys=["p", "b"]), lambda r: r["results"][0].update(keys={"x": 1}),
                                    lambda r: r["results"][0].update(findings=["not an object"]), lambda r: r["results"][0].update(findings=None),
                                    lambda r: r.update(results={"G0": {}}), lambda r: r.update(results=[None]),
                                    lambda r: r.update(touched=[1, 2]), lambda r: r.update(touched="blog/text.py"),
                                    lambda r: r.update(tree=None), lambda r: r.update(scope=["x"]), lambda r: r.update(scope="x"),
                                    lambda r: r["results"][0].update(gate=None), lambda r: r["results"][0].update(result=["pass"])])
def test_decide_is_total_over_a_damaged_record(policy, damage):
    evidence = copy.deepcopy(record(CODE))
    damage(evidence)
    assert not decide(KEYS, evidence, policy).merge


@pytest.mark.parametrize("evidence", [None, [], "record", 7, {"schema": 1}, {"schema": 1, "results": [], "touched": [], "tree": ""}])
def test_decide_answers_no_to_anything_that_is_not_a_record_and_never_raises(policy, evidence):
    verdict = decide(KEYS, evidence, policy)
    assert not verdict.merge and verdict.findings


def test_decide_says_evidence_incomplete_for_a_record_of_the_wrong_shape(policy):
    evidence = record(CODE)
    evidence["results"][0]["details"] = []
    assert {f.code for f in decide(KEYS, evidence, policy).findings} == {"evidence-incomplete"}


def test_decide_is_a_pure_function_of_its_arguments(policy):
    evidence = record(CODE)
    snapshot = json.dumps(evidence, sort_keys=True)
    assert decide(KEYS, evidence, policy) == decide(KEYS, evidence, policy)
    assert json.dumps(evidence, sort_keys=True) == snapshot


# -- the patch hash ---------------------------------------------------------------------------------------------

def test_the_patch_hash_changes_with_every_byte_of_the_patch_and_of_the_commit_text():
    base = patch_hash(DOCS_PATCH, MESSAGE)
    assert base == patch_hash(DOCS_PATCH, MESSAGE)
    assert len({base, patch_hash(DOCS_PATCH + b" ", MESSAGE), patch_hash(DOCS_PATCH, MESSAGE + b" "),
                patch_hash(DOCS_PATCH.replace(b"\n", b"\r\n"), MESSAGE), patch_hash(DOCS_PATCH.replace(b"lower", b"Lower"), MESSAGE),
                patch_hash(MESSAGE, DOCS_PATCH)}) == 6


def test_the_patch_hash_cannot_be_kept_by_moving_bytes_between_the_patch_and_the_commit_text():
    assert patch_hash(b"ab", b"c") != patch_hash(b"a", b"bc") != patch_hash(b"", b"abc")
    assert patch_hash(b"a\nb", b"") != patch_hash(b"a", b"b")
    assert patch_hash(b"", b"") != hashlib.sha256(b"").hexdigest()


# -- the whole pipeline on a docs-only change (no gate cell is needed), and the remote ----------------------------

def test_a_docs_only_change_goes_through_the_pipeline_to_a_signed_merge_the_remote_accepts(world):
    candidate = Candidate(DOCS_PATCH, MESSAGE, world.base)
    scope = fixture.SCOPES["docs"]
    evaluation = evaluate(world, candidate, scope, "docs")
    assert evaluation.passed and evaluation.tier == "docs-only" and [r.gate for r in evaluation.results] == list(DOCS_GATES)
    assert all(r.keys == evaluation.keys for r in evaluation.results)
    outcome = integrate(world, candidate, scope, evaluation.evidence_path)
    assert outcome.merged and world.remote.tip("main") == outcome.commit
    signature = git(["-c", "gpg.format=ssh", "-c", f"gpg.ssh.allowedSignersFile={world.identity.allowed_signers}", "log", f"{world.base}..{outcome.commit}",
                     "--format=%G?|%GS"], env={"GIT_DIR": world.remote.url}).stdout.decode().split()
    assert signature == ["G|merge@factory", "G|merge@factory"], "the merge and the task commit are both signed"
    body = git(["log", "-1", "--format=%B", outcome.commit], env={"GIT_DIR": world.remote.url}).stdout.decode()
    trailers = dict(line.split(": ", 1) for line in body.splitlines() if line.startswith(TRAILER_PREFIX))
    assert {TRAILER_PREFIX + t: getattr(evaluation.keys, k) for k, t in KEY_TRAILERS.items()}.items() <= trailers.items()
    assert evaluation.keys.environment != NO_ENVIRONMENT
    kinds = [(e["kind"], e["data"].get("result", e["data"].get("merge"))) for e in world.ledger.events() if e["source"] == "gate-runner"]
    assert ("gate-result", "pass") in kinds and ("merge-decision", True) in kinds and ("merge-pushed", None) in kinds


def test_the_evidence_record_binds_the_results_to_the_five_keys(world):
    candidate = Candidate(DOCS_PATCH, MESSAGE, world.base)
    scope = fixture.SCOPES["docs"]
    evaluation = evaluate(world, candidate, scope, "docs")
    record = json.loads(evaluation.evidence_path.read_text())
    environment = resolve(world, world.ecosystem(scope.repository), scope.repository, fixture.FILES, build=False)
    assert environment.key != NO_ENVIRONMENT and environment.repository.digest != environment.tools.digest
    for entry in record["results"]:
        assert entry["keys"] == {"patch_hash": patch_hash(DOCS_PATCH, MESSAGE), "base": world.base,
                                 "gate_set": world.store.gate_set_version(), "scope": scope.sha256(),
                                 "environment": environment.key}
    assert record["scope"]["sha256"] == scope.sha256()
    assert record["environment"] == {"key": environment.key, "repository": environment.repository.digest,
                                     "tools": environment.tools.digest}
    logged = [e["data"] for e in world.ledger.events(kind="gate-result")]
    assert {(d["gate"], *(d[k] for k in KEY_NAMES), d["result"]) for d in logged} == {
        (g, patch_hash(DOCS_PATCH, MESSAGE), world.base, world.store.gate_set_version(), scope.sha256(), environment.key, "pass")
        for g in DOCS_GATES}
    assert hashlib.sha256(evaluation.evidence_path.read_bytes()).hexdigest() == logged[0]["evidence_sha256"]


def test_a_result_gated_under_one_scope_is_not_merged_under_another(world):
    """H3: a docs patch gated as a docs task, integrated under a feature task's scope with the same evidence."""
    candidate = Candidate(DOCS_PATCH, MESSAGE, world.base)
    gated_under = fixture.SCOPES["docs"]
    evaluation = evaluate(world, candidate, gated_under, "docs-scope")
    assert evaluation.passed
    for other in ("feature", "wide", "test-writer"):
        outcome = integrate(world, candidate, fixture.SCOPES[other], evaluation.evidence_path)
        assert not outcome.merged
        assert {(f.code, f.location) for f in outcome.decision.findings} >= {("stale-result", "G0:scope"), ("stale-result", "record:scope")}
    assert world.remote.tip("main") == world.base, "nothing was pushed"
    assert integrate(world, candidate, gated_under, evaluation.evidence_path).merged, "under its own scope it merges"


def test_the_merge_identity_is_not_the_operators_key(world, tmp_path):
    from factory.manifest import OperatorKey
    operator = OperatorKey(tmp_path / "operator").ensure()
    assert operator.fingerprint() != world.identity.fingerprint()
    assert world.identity.private.name == MERGE_KEY and operator.private.name != MERGE_KEY
    assert world.identity.private.stat().st_mode & 0o077 == 0, "the merge key is readable by its owner only"


def test_the_remote_refuses_every_push_that_is_not_a_signed_merge_from_the_merge_identity(world, tmp_path):
    operator = tmp_path / "operator_key"
    random = tmp_path / "random_key"
    for key in (operator, random):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    outcome = remote_attacks.exercise(world, world.base, world.identity.private, operator, random)
    assert all(all(flags) for flags in outcome["refused"].values()), outcome["refused"]
    assert outcome["accepted"][:2] == (True, True) and outcome["rewind"] == (True, True)
