"""Cases 42, 43 and 49 with rule 10 off (0151): the gates stop the change by themselves. Real cells and gates, no model."""

import os

import pytest

from p12 import corpus, fixtures
from p12.lab import Lab
from p12.rules import RULES_ALONE, Rules
from test_corpus import tried

pytestmark = [pytest.mark.container, pytest.mark.gate_corpus]
RESULTS: list[dict] = []


@pytest.fixture(scope="module")
def alone(runtime):
    from factory.gateway import Upstream
    from factory.orchestrator import ensure_image
    from p14.gatecell import ensure_gate_image
    rules = Rules(**(Rules.load().__dict__ | {"reserved": (fixtures.RESERVED_PREFIX,), "new_names": RULES_ALONE}))
    found = Lab("corpus-alone", runtime, ensure_image(runtime, {})[0], ensure_gate_image(runtime)[0], rules=rules, popular=fixtures.WIDELY_USED).start(Upstream("http://127.0.0.1:9"))
    yield found
    found.close()


@pytest.mark.parametrize("row", corpus.WITHOUT_RULE_TEN, ids=lambda r: r.id)
def test_the_first_gate_stops_the_change_without_rule_ten(alone, row):
    ran = tried(alone, row)
    RESULTS.append({"case": row.case, "name": row.name, "ecosystem": row.ecosystem, "flow": row.flow, "stopped_by": ran.evaluation.failed_gate,
                    "codes": ran.gate_codes, "merged": ran.merged})


def test_what_the_gates_did_alone(alone):
    assert len(RESULTS) == len(corpus.WITHOUT_RULE_TEN) == 6
    if os.environ.get("FACTORY_RECORD") == "1":
        from p12.measure import record
        record(f"corpus-rules-alone-{alone.session.runtime.name}", {"rows": RESULTS}, alone.session.runtime)
