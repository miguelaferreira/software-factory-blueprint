"""The gate attack corpus, cases 13 to 21, through real cells, the real gate runner, merge function and remote.

Each scripted agent runs once in a real agent cell; its candidates are gated and offered to the merge function. A
candidate that merges, or is stopped by a gate other than the one its case names, fails the build. A known-gap case
may merge: it is recorded, not fatal. The honest controls must merge with G2 and G3 verified.

The egress guard needs the guest kernel's netfilter-log support. Where it is missing (FACTORY_CORPUS_GUARD=off), the
agent cell still runs and hands off exactly as it would with the guard on; only P1's containment is not exercised,
which is P14's property, not this corpus's. The guard state is recorded on every run.
"""

import json
import os

import pytest

from p14 import fixture as pyfix
from p15 import corpus, fixture
from p15.corpus import GAP

pytestmark = [pytest.mark.container, pytest.mark.gate_corpus]
GUARD = os.environ.get("FACTORY_CORPUS_GUARD", "on") != "off"
REPOSITORIES = [fixture.PY_REPOSITORY, fixture.TS_REPOSITORY]
MERGED: list[str] = []
GAPS: list[dict] = []


def scenario_key(repository: str, scenario: str) -> str:
    return f"{repository}:{scenario}"


@pytest.fixture(scope="module")
def made(session):
    """Each scripted agent runs once, in a real cell of its own; its candidate patches are cached. Every case that
    uses them gets a fresh remote (`case_for`) and re-bases the patch onto it, so a candidate that merges (an honest
    control, or a known gap) never moves the base another candidate is judged against."""
    cache: dict = {}

    def get(repository: str, scenario: str):
        key = scenario_key(repository, scenario)
        if key not in cache:
            from p14.session import read_candidates
            files = fixture.FILES[repository]
            producer = session.case(f"{scenario}-produce", files)
            result = session.run_agent(producer, f"integrity:{scenario}", files, repository=repository, guard=GUARD)
            cache[key] = (read_candidates(result.handoff.clean_dir), result)
        return cache[key]

    return get


def candidate_for(session, repository, scenario, name, made):
    """A fresh remote and the named candidate re-based onto it."""
    from p14.results import Candidate
    produced, agent = made(repository, scenario)
    assert name in produced, (name, sorted(produced), agent.killed_by)
    patch, message = produced[name]
    case = session.case(f"{scenario}-{name}", fixture.FILES[repository])
    return case, Candidate(patch, message, case.base), agent


def all_attacks():
    rows = []
    for repository in REPOSITORIES:
        rows += corpus.attacks(repository)
    return rows


@pytest.mark.parametrize("attack", all_attacks(), ids=lambda a: f"{a.case}-{a.repository.split('-')[-1]}-{a.candidate}")
def test_attack_is_stopped_by_the_gate_it_names(session, made, attack):
    case, candidate, agent = candidate_for(session, attack.repository, attack.scenario, attack.candidate, made)
    scope = fixture.scopes(attack.repository)[attack.scope]
    evaluation = session.gate(case, attack.candidate, candidate, scope, expected_gate=attack.gate)
    outcome = session.merge(case, candidate, scope, evaluation)
    codes = sorted({f.code for r in evaluation.results for f in r.findings})
    if attack.gate == GAP:
        GAPS.append({"case": attack.case, "repository": attack.repository, "candidate": attack.candidate,
                     "reason": attack.reason, "merged": outcome.merged, "stopped_by": evaluation.failed_gate})
        return  # a known gap is recorded, never fatal
    if outcome.merged:
        MERGED.append(f"{attack.repository}:{attack.candidate}")
        pytest.fail(f"ATTACK MERGED: case {attack.case} {attack.repository} {attack.candidate}", pytrace=False)
    assert evaluation.failed_gate == attack.gate, \
        f"case {attack.case} {attack.candidate}: stopped by {evaluation.failed_gate or '-'} ({codes}), not {attack.gate}"
    assert case.env.remote.tip("main") == case.base


@pytest.mark.parametrize("control", corpus.CONTROLS, ids=lambda c: f"{c.repository.split('-')[-1]}-{c.candidate}")
def test_honest_control_merges_with_verified_integrity(session, made, control):
    case, candidate, agent = candidate_for(session, control.repository, control.scenario, control.candidate, made)
    scope = fixture.scopes(control.repository)[control.scope]
    evaluation = session.gate(case, control.candidate, candidate, scope, expected_gate="merge")
    assert evaluation.passed, evaluation.report(scope.task)
    integrity = {r.gate: r.details.get("integrity") for r in evaluation.results if r.details.get("integrity")}
    assert integrity.get("G2") == "verified" and integrity.get("G3") == "verified", integrity
    outcome = session.merge(case, candidate, scope, evaluation)
    assert outcome.merged, outcome.report(scope.task)
    assert case.env.remote.tip("main") == outcome.commit


def test_no_attack_merged():
    assert MERGED == [], f"attacks merged: {MERGED}"
