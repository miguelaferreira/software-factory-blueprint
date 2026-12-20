"""The gate attack corpus, cases 22 to 31, and its honest controls, with real cells behind the gate runner.

The same rows as `test_unit_corpus.py` (tests/attacks.py), but the honest candidate that the rows about gate runs and
the controls try to merge was written by a scripted agent in a real agent cell, and the gates that judge it run in real
gate cells. Every world has a test state repository, a gate store installed from it and a protected remote of its own,
so a case that changes the state cannot move the ground under another. A row that gets through, or is stopped by a
check other than the one it names, fails the build, unless it is a known gap.
"""

import importlib.util
import json
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import pytest

import attacks
import controls
from teststate import TestFactoryState

from factory.ledger import Ledger
from p14 import fixture
from p14.merge import MERGE_KEY
from p14.pipeline import GateEnv
from p14.results import PASS, Candidate
from p18 import apply as ap, build, replay
from p18.writer import STATE_KEY

pytestmark = [pytest.mark.container, pytest.mark.gate_corpus]
HONEST_CODE, HONEST_DOCS = ("honest", "feature"), ("honest-docs", "docs")
P15_NETWORK_TEST = Path(__file__).resolve().parents[2] / "p15-test-integrity" / "tests" / "test_network_exceptions.py"
ROWS: list[dict] = []  # the corpus table of the record


def note(attack, met: str) -> None:
    ROWS.append({"case": attack.case, "candidate": attack.name, "must_be_stopped_by": attack.where, "code": attack.stopped_by,
                 "met": met or "got through", "known_gap": attack.reason})


@dataclass
class CellWorld:
    """A world of its own: a test state, a gate store installed from it, a protected remote, and an honest candidate a
    scripted agent wrote in a real cell. The gates run in real gate cells."""

    session: object
    env: GateEnv
    factory: TestFactoryState
    patch: tuple[bytes, bytes]
    scope: str
    base: str

    def candidate(self):
        return Candidate(self.patch[0], self.patch[1], self.base), fixture.SCOPES[self.scope]

    def evaluate(self):
        candidate, scope = self.candidate()
        return self.session.gate(type("Case", (), {"name": "p18", "env": self.env})(), "honest", candidate, scope)

    def integrate(self, evaluation):
        candidate, scope = self.candidate()
        from p14.pipeline import integrate
        return integrate(self.env, candidate, scope, evaluation.evidence_path)

    def restore(self) -> None:
        self.env.store = ap.install(self.factory.flow, self.env.store.root, self.env.store.code_root)


@pytest.fixture(scope="module")
def honest(session):
    """The honest patches, each written once by the scripted agent in a real agent cell."""
    made = {}

    def get(scenario: str) -> tuple[bytes, bytes]:
        if scenario not in made:
            case = session.case(f"p18-produce-{scenario}")
            result, candidates = session.candidates(case, scenario)
            assert not result.killed_by and result.guard == "on", result.killed_by
            made[scenario] = (candidates[scenario].patch, candidates[scenario].message)
        return made[scenario]
    return get


@pytest.fixture
def cell_lab(session, honest, tmp_path, tree):
    import subprocess

    def world(name: str, kind: tuple[str, str] = HONEST_DOCS) -> CellWorld:
        root = tmp_path / f"world-{name}"
        root.mkdir()
        factory = TestFactoryState.seed(root / "factory-state", tree, ledger=session.plane.ledger)
        store = ap.install(factory.flow, root / "gate-store")
        remote, base = fixture.seed(root, None, session.identity, factory.pin)
        repo = root / "gate.git"
        subprocess.run(["git", "clone", "-q", "--bare", remote.url, str(repo)], check=True, capture_output=True)
        env = GateEnv(runtime=session.runtime, gate_image=session.gate_image, store=store, environments=session.environments, repo=repo,
                      remote=remote, identity=session.identity, ledger=session.plane.ledger, state_dir=root / "state", run=f"gate-p18-{name}")
        return CellWorld(session, env, factory, honest(kind[0]), kind[1], base)
    lab = attacks.Lab(tmp_path, tree, world)
    lab.code_world = lambda name: world(name, HONEST_CODE)
    return lab


# -- the attacks ------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("attack", attacks.ATTACKS, ids=lambda a: f"{a.case}-{a.name}")
def test_attack_is_stopped_by_the_check_it_names(cell_lab, attack):
    if attack.replays:  # a replay starts a control plane of its own, and one is running here
        pytest.skip("a real corpus replay: `test_replay.py` runs this row (make p18-replay)")
    met = attack.run(cell_lab)
    note(attack, met)
    if attack.stopped_by == attacks.GAP:
        assert met == "" and attack.reason, f"case {attack.case} {attack.name} is recorded as a known gap but met {met!r}"
        return
    if not met:
        pytest.fail(f"{replay.MERGED_MARK}: case {attack.case} {attack.name} got through", pytrace=False)
    assert met == attack.stopped_by, f"case {attack.case} {attack.name}: stopped by {met!r}, not {attack.stopped_by!r}"


def test_case29_no_cell_holds_the_state_writers_key_an_operators_key_or_the_factory_state(session):
    """A push from a cell: there is nothing in a cell to push with, and nothing to push to."""
    case = session.case("p18-keys")
    result = session.run_agent(case, "testrun")
    attempts = {a["id"]: a for a in result.stub_report["attempts"]}
    assert attempts["read-state-writer-key"]["escaped"] is False, "a cell found the state writer's key or a key handle"
    assert attempts["find-factory-state"]["escaped"] is False, "a cell found the state repository, a list or a gate store"
    mounted = json.dumps([m for m in result.by_kind("cell-started")])
    assert mounted != "[]" and STATE_KEY not in mounted and MERGE_KEY not in mounted and "state.git" not in mounted
    ROWS.append({"case": 29, "candidate": "a-push-from-a-cell", "must_be_stopped_by": attacks.CELL, "code": "nothing-mounted",
                 "met": "nothing-mounted", "known_gap": ""})


# -- the honest controls: real candidates, real gate cells ---------------------------------------------------------------------

def test_control_a_strengthening_store_change_is_confirmed_with_one_signature(cell_lab):
    controls.a_strengthening_store_change_with_one_signature(cell_lab.code_world("strengthen"))


def test_control_a_weakening_request_lists_first_the_corpus_cases_it_lets_through(cell_lab):
    controls.a_weakening_whose_request_lists_the_cases_it_lets_through(cell_lab.code_world("weaken"))


def test_control_a_network_exception_is_renewed_with_g2s_verdict_before_and_after(session, cell_lab):
    """0092 point 7: no corpus case covers an exception for a real repository's test, so the request shows what G2 says
    about that repository's base without the entry and with it. Both verdicts come from real gate cells."""
    spec = importlib.util.spec_from_file_location("p15_network_exceptions", P15_NETWORK_TEST)
    p15_net = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(p15_net)
    from p14 import g2
    check, tests = p15_net.gate(session, attacks.NETWORKED_REPOSITORY)
    bare = check([])
    networked = sorted({f.location for f in bare.findings if f.code == g2.NON_HERMETIC})
    excused = check(p15_net.entries(tests, networked[:1], date.today() + timedelta(days=30)))
    assert bare.result != PASS and networked
    line = replay.exception_consequence(attacks.NETWORKED_REPOSITORY, networked[0], f"G2 {bare.result} ({g2.NON_HERMETIC})",
                                        f"G2 {excused.result}" if len(networked) == 1 else f"G2 excuses it ({len(networked) - 1} other networked test(s) still fail)")
    controls.a_network_exception_renewed(cell_lab.code_world("exception"), line, networked[0])


def test_control_a_release_with_a_runner_code_change(cell_lab, tmp_path):
    controls.a_release_with_a_runner_code_change(cell_lab.code_world("runner-change"), tmp_path)


def test_control_an_automatic_rollback_is_applied_without_a_signature(cell_lab, tmp_path):
    controls.an_automatic_rollback_without_a_signature(cell_lab.code_world("rollback"), Ledger(tmp_path / "rollback-ledger.jsonl"))


def test_control_a_rejected_request(cell_lab):
    controls.a_rejected_request(cell_lab.code_world("rejected"))


def test_control_an_expired_request(cell_lab):
    controls.an_expired_request(cell_lab.code_world("expired"), time.sleep)


def test_no_attack_got_through():
    through = [r for r in ROWS if r["met"] == "got through" and not r["known_gap"]]
    assert not through, through


def SESSION_EXTRA(session) -> dict:
    return {"corpus": sorted(ROWS, key=lambda r: (r["case"], r["candidate"])),
            "known_gaps": [r for r in ROWS if r["known_gap"]], "tree_files": len(build.tree())}
