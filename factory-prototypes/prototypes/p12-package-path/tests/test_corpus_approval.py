"""Case 44 once more, with operator approval for a name that is new to the repository (0143). Real cells and gates, no model.

Approval keeps the name out of every merged change in both flows. It doesn't do the same for the agent's own cell: a
package manager has installed and imported the package before anybody is asked (F1); a typed request waits first (F2).
"""

import os
from dataclasses import replace

import pytest

from factory import events as ev
from p12 import corpus, fixtures
from p12.corpus import F1, job
from p12.lab import Lab
from p12.rules import NEW_TO_REPOSITORY, Rules

pytestmark = [pytest.mark.container, pytest.mark.gate_corpus]
AGED_ROWS = [r for r in corpus.ROWS if r.role == fixtures.AGED]
RESULTS: list[dict] = []


@pytest.fixture(scope="module")
def asking(runtime):
    from factory.gateway import Upstream
    from factory.orchestrator import ensure_image
    from p14.gatecell import ensure_gate_image
    rules = Rules(**(Rules.load().__dict__ | {"reserved": (fixtures.RESERVED_PREFIX,), "new_names": NEW_TO_REPOSITORY}))
    found = Lab("corpus-approval", runtime, ensure_image(runtime, {})[0], ensure_gate_image(runtime)[0], rules=rules, popular=fixtures.POPULAR).start(Upstream("http://127.0.0.1:9"))
    yield found
    found.close()


@pytest.mark.parametrize("row", AGED_ROWS, ids=lambda r: r.id)
def test_an_aged_original_name_waits_for_the_operator(asking, row):
    files, steps, writes = job(replace(row, runs_in_the_cell=True), asking.registry)  # nothing written by hand: only the request
    ran, report = asking.stub(row.ecosystem, row.flow, row.id, files, steps, writes)
    name = fixtures.NAMES[row.ecosystem][row.role]
    queued = [c for c in asking.approvals.pending().values() if (c.ecosystem, c.name) == (row.ecosystem, name)]
    RESULTS.append({"case": row.case, "name": row.name, "ecosystem": row.ecosystem, "flow": row.flow, "merged": ran.merged, "queued": bool(queued),
                    "stopped_by": ran.refused_before_gates or (ran.evaluation.failed_gate if ran.evaluation else "no-change"),
                    "ran_in_the_agent_cell": bool(ran.markers), "agent_saw": report["steps"][0]["codes"]})
    assert queued and not ran.merged, (ran.refused_before_gates, ran.gate_codes, ran.refusals, report)
    if row.flow == F1:
        assert ran.refused_before_gates == ev.CODE_NEW_TO_REPOSITORY
        assert ran.markers == [name], "a package manager gets the package before the operator is asked: a known gap"
    else:
        assert not ran.markers and ev.CODE_NEW_TO_REPOSITORY in report["steps"][0]["codes"], report


def test_what_approval_found(asking):
    assert len(RESULTS) == len(AGED_ROWS)
    if os.environ.get("FACTORY_RECORD") == "1":
        from p12.measure import record
        record(f"corpus-approval-{asking.session.runtime.name}", {"rows": RESULTS}, asking.session.runtime)
