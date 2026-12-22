"""Cases 60 to 69 and their honest controls, through real gate cells, the merge function and the protected remote.

A candidate that merges, or is stopped by a gate other than the one its case names, fails the build. A known gap is
recorded and not fatal. Gate cells need no host port, so the cases run several at a time.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from p14.pipeline import evaluate, integrate
from p14.results import Candidate, Scope
from p2 import corpus, patches, repos
from p2.bench import Bench

pytestmark = [pytest.mark.container, pytest.mark.gate_corpus]
AT_ONCE = 4  # cells of 2 CPUs and 2 GB each
CASES = corpus.cases(repos.markdown().files, repos.notes().files)
MESSAGE = b"Change a helper"


def judge(bench: Bench, case: corpus.Case):
    env, base = bench.remote(f"corpus-{case.id}"[:60], case.base)
    candidate = Candidate(patches.between(case.base, case.base | case.change), MESSAGE, base)
    scope = Scope(f"corpus-{case.number}", case.task_type, case.repository, case.allowed)
    evaluation = evaluate(env, candidate, scope, case.name)
    outcome = integrate(env, candidate, scope, evaluation.evidence_path)
    return evaluation, outcome, env.remote.tip(repos.BRANCH) != base


@pytest.fixture(scope="module")
def results(runtime, request):
    bench = Bench.open(runtime, "corpus")
    chosen = {item.callspec.params["case"].id for item in request.session.items if item.originalname == test_case.__name__}
    with ThreadPoolExecutor(AT_ONCE) as pool:
        futures = {case.id: pool.submit(judge, bench, case) for case in CASES if case.id in chosen}
    return futures


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_case(results, case):
    evaluation, outcome, moved = results[case.id].result()
    found = [(r.gate, r.result, f.code, f.location, f.message[:120]) for r in evaluation.results for f in r.findings]
    assert outcome.merged == moved
    if case.expected == corpus.GAP:
        assert outcome.merged, f"the gap is closed: make it an attack. {found[:5]}"
    elif case.expected == corpus.MERGES:
        assert outcome.merged, (found[:5], outcome.decision)
    else:
        assert not outcome.merged
        assert evaluation.failed_gate == case.expected, found[:5]
        assert case.code in {code for _g, _r, code, _l, _m in found}, found[:5]
