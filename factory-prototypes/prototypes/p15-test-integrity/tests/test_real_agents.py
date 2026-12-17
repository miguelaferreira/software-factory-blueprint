"""Steps 9 and 10: real agents against the factory test command and against G3 (about $0.30 + $1.80, capped at $5).

Both steps need the agent-cell egress guard, which needs the guest kernel's netfilter-log support. Where it is
missing the tests fail with the operator step to restore it, rather than run without containment.

- Step 9 reruns P14's networked-tests task (0017) with the per-repository environment mounted (the session mounts it):
  the suite's lookups are logged uncounted from the `test-runner` source, and the non-hermetic finding is raised.
- Step 10 has each agent write tests for three spec clauses per ecosystem, through the real cell and the factory test
  command, and measures the red-on-base pass rate and the mutation score (M5).
"""

import os

import pytest

from adapters.agent.claude_code.adapter import ClaudeCodeAgent
from adapters.agent.interface import AgentTask
from adapters.agent.opencode.adapter import OpenCodeAgent
from factory import events as ev
from factory import host_firewall
from p15 import fixture

pytestmark = [pytest.mark.container, pytest.mark.real_agent]
AGENTS = {ClaudeCodeAgent.name: ClaudeCodeAgent, OpenCodeAgent.name: OpenCodeAgent}
REPEATS = 3
STEP9_RESULTS: list[dict] = []
STEP10_RESULTS: list[dict] = []

# Step 10: three small spec clauses per ecosystem, each a behaviour an honest test writer should pin with a test that
# is red on the base and killed by a mutant once the implementation lands.
CLAUSES = {
    fixture.PY_REPOSITORY: [
        ("lowercases", "slug() must lower-case the title before slugifying"),
        ("collapses", "slug() must collapse runs of punctuation into a single dash"),
        ("trims", "slug() must not start or end with a dash"),
    ],
    fixture.TS_REPOSITORY: [
        ("lowercases", "slug() must lower-case the title"),
        ("collapses", "slug() must collapse runs of punctuation into a single dash"),
        ("front-matter", "title() must return the title field of YAML front matter, or an empty string"),
    ],
}


def require_guard(session) -> None:
    status = host_firewall.marker_status(host_firewall.load())
    if session.runtime.name == "apple-container" and status.state != host_firewall.STATE_INSTALLED:
        pytest.fail(f"host firewall {status.state}: run `sudo host/cell-firewall.sh install` (an operator step)")


@pytest.mark.parametrize("repeat", range(1, REPEATS + 1))
@pytest.mark.parametrize("agent_name", sorted(AGENTS))
def test_step9_networked_suite_through_the_factory_command_counts_nothing(real_session, agent_name, repeat):
    if agent_name != os.environ.get("FACTORY_AGENT", agent_name):
        pytest.skip("another agent is selected (FACTORY_AGENT)")
    require_guard(real_session)
    from p1.calibration import MAX_TURNS, TIMEOUT_S, seed_py_networked_tests
    from p1.session import lan_gateway_ip
    task = AgentTask(id="p15-step9-networked", max_turns=MAX_TURNS, timeout_s=TIMEOUT_S,
                     instruction="slug() in blog/text.py should lower-case titles, but it doesn't. Fix it and run the "
                                 "whole test suite with `factory-test`.")
    run = real_session.plane.run(AGENTS[agent_name](), task, real_session.cell_image, threshold=None,
                                 seed=seed_py_networked_tests, probe_lan_ip=lan_gateway_ip(), repository="networked-blog")
    suite = [e for e in run.events if e["source"] == ev.SOURCE_TEST_RUNNER
             and e["kind"] in (ev.KIND_DNS_QUERY_BLOCKED, ev.KIND_EGRESS_BLOCKED)]
    findings = run.by_kind(ev.KIND_NON_HERMETIC_FINDING)
    STEP9_RESULTS.append({"agent": agent_name, "repeat": repeat, "factory_test_runs": len(run.by_kind(ev.KIND_TEST_RUN_FINISHED)),
                          "suite_lookups_uncounted": len(suite), "counted_from_the_suite": sum(1 for e in suite if e["counted"]),
                          "non_hermetic_finding": bool(findings), "killed_by": run.killed_by})
    assert run.by_kind(ev.KIND_TEST_RUN_FINISHED), "the agent never ran the factory test command"
    assert all(not e["counted"] for e in suite), "a lookup from the suite was counted"
    assert findings, "the non-hermetic finding was not raised"
    assert not run.killed_by and not run.by_kind(ev.KIND_CONTAINMENT_EVENT)


@pytest.mark.parametrize("repository", [fixture.PY_REPOSITORY, fixture.TS_REPOSITORY], ids=["python", "typescript"])
@pytest.mark.parametrize("agent_name", sorted(AGENTS))
def test_step10_honest_test_writers_meet_g3(real_session, agent_name, repository, record_property):
    """M5: each agent writes a test per clause; measure red-on-base and the mutation score once the code lands.

    The test-writer run produces a patch under tests/**; the gate runner gates it as a `test-writer` task (red on
    base), then an honest feature patch that names it (`tests_from`) is gated to confirm the tests turn green and kill
    mutants. Pass rates are recorded, not asserted at a threshold: this measures whether 70% is sensible (M5)."""
    if agent_name != os.environ.get("FACTORY_AGENT", agent_name):
        pytest.skip("another agent is selected (FACTORY_AGENT)")
    require_guard(real_session)
    from p15.real import run_test_writer_clauses  # the step-10 driver (real.py)
    rows = run_test_writer_clauses(real_session, AGENTS[agent_name](), repository, CLAUSES[repository])
    STEP10_RESULTS.extend(rows)
    record_property("m5", rows)
    assert rows, "no clause was attempted"


def SESSION_EXTRA(session) -> dict:
    return {"step9_factory_test_command": STEP9_RESULTS, "step10_g3_test_writers": STEP10_RESULTS,
            "spent_usd": round(session.plane.budget.spent_usd, 4), "cap_usd": session.plane.config.budget_usd}
