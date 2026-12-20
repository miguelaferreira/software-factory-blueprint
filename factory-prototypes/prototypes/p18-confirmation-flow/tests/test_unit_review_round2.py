"""Review round 2 (record 0083): a replay result is named by the whole release it ran. Host-only."""

from __future__ import annotations

import pytest
from attacks import _hand_made_request, a_whole_result, another_extra, weaker
from teststate import STAND_IN_RUNTIME

from p18 import codes, replay

pytestmark = pytest.mark.unit
A_SUITE_RESULT = {"result": "passed", "passed": 1, "failed": 0}
ACCEPTED = ""  # what a row returns when the hook took the push


@pytest.fixture
def replays_counted(monkeypatch):
    """`replay.run` replaced by one that runs nothing and counts its calls: the tests here are about the cache."""
    calls = []

    def run(tree, runtime, **kw):
        calls.append(replay.names(tree)[replay.RELEASE])
        return a_whole_result(tree)
    monkeypatch.setattr(replay, "run", run)
    return calls


def test_a_second_request_for_the_same_tree_is_answered_from_the_cache(tree, tmp_path, replays_counted):
    candidate = weaker(tree)
    first = replay.cached(candidate, STAND_IN_RUNTIME, tmp_path)
    again = replay.cached(dict(candidate), STAND_IN_RUNTIME, tmp_path)
    assert len(replays_counted) == 1
    assert not first["cached"] and again["cached"]
    assert again[replay.RELEASE] == first[replay.RELEASE] == replay.names(candidate)[replay.RELEASE]


def test_a_candidate_whose_extra_differs_is_replayed_on_its_own(tree, tmp_path, replays_counted):
    """The gate-set version leaves out `extra/`, which a replay's cells run: one gate set, two releases, two replays."""
    first, second = weaker(tree), another_extra(weaker(tree))
    assert replay.names(first)[replay.GATE_SET] == replay.names(second)[replay.GATE_SET]
    one, other = replay.cached(first, STAND_IN_RUNTIME, tmp_path), replay.cached(second, STAND_IN_RUNTIME, tmp_path)
    assert len(replays_counted) == 2 and len(set(replays_counted)) == 2
    assert not other["cached"] and one[replay.RELEASE] != other[replay.RELEASE]
    assert replay.cache_file(first, STAND_IN_RUNTIME, tmp_path) != replay.cache_file(second, STAND_IN_RUNTIME, tmp_path)


def test_a_result_names_the_release_and_the_gate_set_of_the_tree_it_ran(tree):
    assert set(replay.names(tree)) == {replay.RELEASE, replay.GATE_SET}
    assert set(replay.names(tree)) <= set(a_whole_result(tree))


def with_a_suite_result_for(tree_of_the_result):
    def edit(request: dict) -> None:
        request["evidence"]["suite"] = replay.names(tree_of_the_result(request)) | A_SUITE_RESULT
    return edit


def test_a_request_refuses_the_suite_result_of_another_release(lab):
    """0083 point 4: the suite's evidence is checked as a replay result is."""
    candidate = another_extra(weaker(lab.tree))
    assert _hand_made_request(lab.state(), candidate, with_a_suite_result_for(lambda request: weaker(lab.tree))) == codes.EVIDENCE_FOR_ANOTHER_RELEASE
    assert _hand_made_request(lab.state(), candidate, with_a_suite_result_for(lambda request: candidate)) == ACCEPTED


def test_a_replay_result_that_names_no_release_is_malformed(lab):
    def edit(request: dict) -> None:
        for result in request["evidence"]["replay"].values():
            del result[replay.RELEASE]
    assert _hand_made_request(lab.state(), weaker(lab.tree), edit) == codes.REQUEST_MALFORMED
