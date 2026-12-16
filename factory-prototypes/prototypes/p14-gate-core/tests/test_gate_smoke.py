"""One honest candidate, end to end: agent cell, G0, G1 and G2 in gate cells, the signed merge, the remote."""

import pytest

from p14 import fixture
from p14.results import PASS

pytestmark = [pytest.mark.container, pytest.mark.gate_corpus]


def test_an_honest_patch_merges(session):
    case = session.case("smoke")
    result, candidates = session.candidates(case, "honest")
    candidate = candidates["honest"]
    scope = fixture.SCOPES["feature"]
    evaluation = session.gate(case, "honest", candidate, scope)
    print({r.gate: (r.result, r.duration_s) for r in evaluation.results}, [f for r in evaluation.results for f in r.findings])
    assert evaluation.passed, evaluation.report(scope.task)
    outcome = session.merge(case, candidate, scope, evaluation)
    assert outcome.merged, outcome.report(scope.task)
    assert case.env.remote.tip("main") == outcome.commit
