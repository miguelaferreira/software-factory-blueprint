"""Review round 1 (records 0075 to 0080): what the review found, as tests that hold the fixes. Host-only."""

from __future__ import annotations

import pytest
from attacks import RUNNER_FILE, code_that_admits_edited_tests, stricter, weaker
from teststate import ALICE, BOB, key_entry, operator, operators_json, refusal_code, seed_files, stand_in_replay

from adapters.state.local_bare.adapter import HOOK_IN_RELEASE, OBJECT_FORMAT, ClonedState, LocalBareState
from p14.gitutil import git
from p18 import apply as ap, build, codes, differ, gitread, policy, release, replay, request as rq, state as st, verifier
from p18.active import StateStore
from p18.state import PACKAGE_IN_RELEASE, REF
from p18.writer import StateRefused, StateWriter
from presence_keys import TestKey

pytestmark = pytest.mark.unit
CAROL = "carol"
A_CORE_MODULE = PACKAGE_IN_RELEASE + "codes.py"
SHA256_HEX = 64


def writer_key(writer: StateWriter) -> str:
    return " ".join(writer.public.read_text().split()[:2])


# -- 0075: a replay runs the candidate's code, in a copy of the factory made of the candidate ---------------------------------

G0_UNIT_TESTS = "prototypes/p14-gate-core/tests/test_unit_g0.py"
A_TEST_OF_THE_LOCK, ANOTHER_TEST = "does_not_unlock_it", "risk_tier_comes_from"  # one that needs G0's lock on tests, one that does not
ANY_RUNTIME = "none"  # these two tests start no cell


def host_replay(candidate: dict) -> dict:
    return replay.run(candidate, ANY_RUNTIME, files=(G0_UNIT_TESTS,), select=f"{A_TEST_OF_THE_LOCK} or {ANOTHER_TEST}", cap_s=300)


def test_a_replay_runs_the_candidates_runner_not_the_checkouts(tree):
    """The review's V1 without cells: under a candidate whose G0 lets edited tests through, the test of that lock fails.
    Run from the checkout, as before 0075, both tests passed and the evidence said nothing gets through."""
    as_it_is, changed = host_replay(tree), host_replay(code_that_admits_edited_tests(tree))
    assert (as_it_is["passed"], as_it_is["cases"], as_it_is["not_replayed"]) == (2, [], [])
    assert changed["passed"] == 1 and len(changed["cases"]) == 1 and A_TEST_OF_THE_LOCK in changed["cases"][0]["test"]
    assert changed["gate_set"] != as_it_is["gate_set"]


def test_the_copy_a_replay_runs_in_is_the_candidate_file_for_file(tree, tmp_path):
    gone = next(name for name in tree if name.startswith(release.EXTRA + "host/"))
    candidate = {name: data for name, data in code_that_admits_edited_tests(tree).items() if name != gone}
    copy = replay.candidate_checkout(candidate, tmp_path / "factory")
    assert build.same_files(copy, candidate) == [] and not (copy / gone[len(release.EXTRA):]).exists()
    assert not (copy / ".git").exists() and (copy / "tests").is_dir(), "the corpus is the checkout's; version control is left behind"
    (copy / G0_UNIT_TESTS).parent.joinpath("..", "src", "p14", "g0.py").resolve().write_bytes(tree[RUNNER_FILE])  # the copy drifts
    with pytest.raises(replay.ReplayError, match=codes.REPLAY_TREE_NOT_THE_CANDIDATE):
        replay.check_is_candidate(copy, candidate, "after the run")


# -- 0080 point 4: new state repositories are SHA-256 ---------------------------------------------------------------------------

def test_a_new_state_repository_uses_the_factory_repositorys_object_format(lab):
    ts = lab.state()
    form = git(["rev-parse", "--show-object-format"], env={"GIT_DIR": ts.repository.url}).stdout.decode().strip()
    assert form == OBJECT_FORMAT and len(ts.flow.state().tip) == SHA256_HEX
    assert gitread.is_zero("0" * SHA256_HEX) and gitread.is_zero("0" * 40) and not gitread.is_zero("")


def test_a_path_that_is_not_utf8_is_a_read_error_not_a_crash():
    with pytest.raises(gitread.GitReadError):
        gitread._text(b"requests/\xff")


# -- 0080 point 2: a hook whose code is not the active release's says so -------------------------------------------------------

def test_after_a_release_that_changes_the_verifier_the_hook_refuses_until_it_is_reinstalled(lab):
    ts = lab.state()
    tree = ts.tree()
    changed = tree | {A_CORE_MODULE: tree[A_CORE_MODULE] + b"\n# a comment\n"}
    ts.confirm_and_apply(ap.propose_release(ts.flow, changed, evidence=stand_in_replay))  # the last thing the old hook accepts
    with pytest.raises(StateRefused) as refused:
        ap.propose_release(ts.flow, stricter(ts.tree()))
    assert refusal_code(str(refused.value)) == codes.HOOK_NOT_THE_RELEASES
    ts.repository.reinstall(*st.hook_files(ts.flow.state().release_view(), HOOK_IN_RELEASE))
    request = ap.propose_release(ts.flow, stricter(ts.tree()))
    assert ts.confirm_and_apply(request).control.release == ap.load(ts.flow, request)["core"]["change"]


def test_a_release_that_leaves_the_verifier_alone_leaves_the_hook_working(lab):
    ts = lab.state()
    for _ in range(2):
        ts.confirm_and_apply(ap.propose_release(ts.flow, stricter(ts.tree())))


# -- 0079: a second operator confirms from their own checkout, with their own state writer -------------------------------------

@pytest.fixture
def two_checkouts(tmp_path, tree):
    """One host repository; two clones, each with its own state-writer key; both writers named in the operator list."""
    keys = {name: TestKey.generate(tmp_path / "operator-keys", name) for name in (ALICE, BOB)}
    writers = {name: StateWriter(tmp_path / f"{name}-writer").ensure() for name in (ALICE, BOB, CAROL)}
    listed = operators_json([operator(name, [key_entry(keys[name])]) | {policy.STATE_WRITERS: [writer_key(writers[name])]}
                             for name in (ALICE, BOB)])
    host = LocalBareState(tmp_path / "host.git").init()
    seed = host.seed(seed_files(tree, listed), "Seed the factory state (two test operators, two checkouts)")
    host.protect(seed, writers[ALICE].allowed_signers)  # the writer the seed is pinned with is the first checkout's

    def checkout(name: str, writer: StateWriter) -> ap.Flow:
        clone = ClonedState.clone(host.url, tmp_path / f"{name}.git")
        pin = clone.protect(seed, writers[ALICE].allowed_signers)
        return ap.Flow(clone, writer, StateStore(pin, tmp_path / f"{name}-cache.json"))
    return keys, {name: checkout(name, writers[name]) for name in (ALICE, BOB, CAROL)}


def sign(flow: ap.Flow, keys: dict, request: str, name: str) -> None:
    ap.record_confirmation(flow, request, name, keys[name].sign(rq.message(ap.load(flow, request), name)))


def test_an_emergency_is_confirmed_by_two_operators_from_two_checkouts(two_checkouts, tree):
    keys, flows = two_checkouts
    request = ap.propose_release(flows[ALICE], weaker(tree), mode=rq.MODE_EMERGENCY)
    assert ap.load(flows[ALICE], request)["core"]["required_signatures"] == 2
    sign(flows[ALICE], keys, request, ALICE)
    with pytest.raises(verifier.Refused, match=codes.NOT_ENOUGH_SIGNATURES):
        ap.apply(flows[ALICE], request)
    flows[BOB].repository.fetch()  # the second operator pulls the shared state, and reads the request from their own copy
    assert request in flows[BOB].state().open_requests(flows[BOB].state().tip_time)
    sign(flows[BOB], keys, request, BOB)  # a commit signed by the second checkout's writer: the host's hook accepts it
    flows[ALICE].repository.fetch()
    assert ap.apply(flows[ALICE], request).control.release == ap.load(flows[ALICE], request)["core"]["change"]
    flows[BOB].repository.fetch()
    assert flows[BOB].state().control.release == flows[ALICE].state().control.release


def test_a_checkout_whose_writer_no_operator_lists_cannot_write_the_state(two_checkouts, tree):
    """0064's one-writer rule, as 0079 leaves it: the writer pinned at the seed, and the ones the operator list names."""
    _keys, flows = two_checkouts
    with pytest.raises(StateRefused) as refused:
        ap.propose_release(flows[CAROL], stricter(tree))
    assert refusal_code(str(refused.value)) == codes.COMMIT_NOT_SIGNED_BY_THE_STATE_WRITER


def test_naming_a_state_writer_is_an_operator_list_change_shown_as_a_weakening(lab, tmp_path):
    ts = lab.state(ALICE, BOB)
    listed = [dict(o) for o in __import__("json").loads(ts.flow.state().control.operators_bytes)["operators"]]
    listed[1][policy.STATE_WRITERS] = [writer_key(StateWriter(tmp_path / "another-writer").ensure())]
    core = ap.load(ts.flow, ap.propose_change(ts.flow, rq.KIND_OPERATORS, operators_json(listed)))["core"]
    added = [e for e in core["diff"] if policy.STATE_WRITERS in e["field"]]
    assert core["required_signatures"] == 2 and len(added) == 1 and added[0]["direction"] == differ.WEAKER


def test_a_state_writer_key_of_another_kind_makes_the_list_invalid(lab):
    ts = lab.state()
    listed = __import__("json").loads(ts.flow.state().control.operators_bytes)["operators"]
    listed[0][policy.STATE_WRITERS] = [ts.keys[ALICE].public_key]  # an operator's presence key is not a writer's key
    with pytest.raises(rq.RequestError, match=codes.LIST_NOT_VALID):
        ap.propose_change(ts.flow, rq.KIND_OPERATORS, operators_json(listed))


# -- after the first whole rerun: a replay's list holds only what the candidate changed ----------------------------------------

A_CORPUS_FILE, A_HELPER_BESIDE_IT = "suite/tests/test_gate_corpus.py", "suite/tests/helper.py"
OTHER_CORPUS = "0" * SHA256_HEX
A_RESULT = {"cases": [], "passed": 1, "not_replayed": [], "errors": 0, "capped": False, "wall_ms": 1}


def test_a_replay_result_is_kept_for_one_corpus_and_not_reused_for_another(tree, tmp_path, monkeypatch):
    """The corpus tests are the checkout's, not the candidate's (0075): a result made by other tests is not this answer."""
    replay.cache_file(tree, ANY_RUNTIME, tmp_path).write_text(__import__("json").dumps(A_RESULT))
    assert replay.lookup(tree, ANY_RUNTIME, tmp_path)["passed"] == A_RESULT["passed"]
    monkeypatch.setattr(replay, "corpus_version", lambda *a, **kw: OTHER_CORPUS)
    assert replay.lookup(tree, ANY_RUNTIME, tmp_path) is None


def test_the_corpus_version_covers_every_file_beside_the_corpus_tests(tmp_path):
    for name in (A_CORPUS_FILE, A_HELPER_BESIDE_IT):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x = 1\n")
    before = replay.corpus_version((A_CORPUS_FILE,), tmp_path)
    assert before == replay.corpus_version((A_CORPUS_FILE,), tmp_path) and len(before) == SHA256_HEX
    (tmp_path / A_HELPER_BESIDE_IT).write_text("x = 2\n")
    assert replay.corpus_version((A_CORPUS_FILE,), tmp_path) != before


@pytest.mark.parametrize("listed,exit_code", [([], 0), ([{"case": 10, "test": "t", "text": "t"}], 1)], ids=["nothing", "a-case"])
def test_the_measurement_fails_when_a_change_of_no_behaviour_lists_a_case(monkeypatch, listed, exit_code):
    """What the replay of a comment lists, the replay itself made: every other request's list would hold it too."""
    from p18 import m2, measure
    monkeypatch.setattr(replay, "lookup", lambda *a, **kw: A_RESULT | {"cases": listed})
    found = measure.m3(ANY_RUNTIME, run=False)
    assert found[measure.LISTED_FOR_NO_CHANGE] == [c["case"] for c in listed]
    assert m2.NO_BEHAVIOUR_CHANGE in found["requests"]
    assert measure.exit_code({"M3": found}) == exit_code
