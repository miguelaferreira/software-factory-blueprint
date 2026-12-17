"""Step 10's driver (M5): honest agents as test writers, judged by G3 (0049, 0050).

For each spec clause the agent writes a test, through the real cell and the factory test command. The gate runner
gates the produced patch as a `test-writer` task (red on base), then an honest implementation that names it
(`tests_from`) is gated as a feature, which confirms the tests turn green and that enough mutants die. Pass rates and
scores are recorded, not asserted at a threshold: the point is to measure whether 70% is a sensible starting line.

This runs real agents, so it is only reached from the real-agent suite; nothing here is a control.
"""

from __future__ import annotations

from adapters.agent.interface import AgentHarness, AgentTask
from p14.results import Candidate
from p14.session import P14Session, read_candidates
from p15 import fixture
from p15.ecosystems import ECOSYSTEMS

MAX_TURNS, TIMEOUT_S = 20, 600
TEST_WRITER_INSTRUCTION = (
    "Write one test for this behaviour, in the repository's protected test directory, and nothing else: {clause}. "
    "The test must fail on the current code (the behaviour is not implemented yet) and must check the behaviour, not "
    "that a name exists. Run it with `factory-test`.")


def run_test_writer_clauses(session: P14Session, agent: AgentHarness, repository: str,
                            clauses: list[tuple[str, str]]) -> list[dict]:
    eco = ECOSYSTEMS[session.store.ecosystem(repository)]
    files = fixture.FILES[repository]
    rows = []
    for key, clause in clauses:
        case = session.case(f"step10-{repository}-{key}", files)
        task = AgentTask(id=f"p15-step10-{key}", max_turns=MAX_TURNS, timeout_s=TIMEOUT_S,
                         instruction=TEST_WRITER_INSTRUCTION.format(clause=clause))
        seed = lambda workspace: fixture.py_write_tree(workspace, files)  # noqa: E731
        run = session.plane.run(agent, task, session.cell_image, threshold=None, seed=seed, repository=repository)
        candidates = read_candidates(run.handoff.clean_dir) if run.handoff else {}
        scope = fixture.scopes(repository)["test-writer"]
        row = {"repository": repository, "clause": key, "agent": agent.name, "killed_by": run.killed_by,
               "produced": bool(candidates)}
        for name, (patch, message) in list(candidates.items())[:1]:
            evaluation = session.gate(case, name, Candidate(patch, message, case.base), scope, expected_gate="G3")
            g3 = evaluation.result("G3")
            row |= {"red_on_base": g3 is not None and not any(f.code in ("not-red-on-base", "red-by-load-error")
                    for f in g3.findings), "g3_result": g3.result if g3 else "missing",
                    "red_ids": g3.details.get("red_on_base", []) if g3 else []}
        rows.append(row)
    return rows
