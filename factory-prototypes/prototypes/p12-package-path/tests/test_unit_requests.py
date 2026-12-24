"""The second round of request cards (0150): a made-up card can't be told by its form, and the record names nobody."""

import base64
import json
import random
import sys
from pathlib import Path

import pytest

from conftest import NOW
from p12.evidence import NAMES_ANOTHER, NAMES_IT, NOT_FETCHED, Evidence, MostUsed
from p12.rules import Popular
from p12.upstream import NotThere

HOME = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HOME / "measure"), str(HOME / "scripts")]

import answer_requests  # noqa: E402
import cards  # noqa: E402

pytestmark = pytest.mark.unit

SEEDS = range(40)
FAMOUS, FAMOUS_NAME = "famous-owner/famous-package", "famous-package"
LABELS = {"Repository", "Downloads", "Dependents", "Published by", "Their other work", "Deprecated", "Names this package", "Stars", "Issues", "Contributors"}


def nothing(url):
    raise NotThere


def maker(seed: int) -> cards.Maker:
    return cards.Maker(random.Random(seed), NOW, {}, {e: Popular([], ()) for e in cards.FORMS})


def lines(seed: int, ecosystem: str, kind: str) -> tuple[dict, str, str]:
    answers, document, name = maker(seed).package(ecosystem, kind)
    form = cards.FORMS[ecosystem]
    facts = form.facts(name, document)
    return dict(Evidence(form, cards.HOST, cards.Faked(answers, nothing).get, MostUsed.of([]), NOW).lines(facts, document)), name, facts


@pytest.mark.parametrize("ecosystem, kind", [(cards.PYPI, cards.QUIET), (cards.NPM, cards.QUIET), (cards.NPM, cards.BOUGHT)])
def test_a_made_up_card_has_every_line_an_honest_one_has(ecosystem, kind):
    for seed in SEEDS:
        found, _, facts = lines(seed, ecosystem, kind)
        assert LABELS <= set(found) and len(found) == len(LABELS) + 1
        assert found["Names this package"] == NAMES_IT
        assert not any(v.startswith(NOT_FETCHED) for v in found.values())
        assert len(facts.releases) >= 5


def test_a_borrowed_link_shows_the_other_project():
    form = cards.FORMS[cards.NPM]
    m = maker(1)
    answers, document, name = m.package(cards.NPM, cards.BORROWED, FAMOUS)
    real = {cards.HOST.repository_url(FAMOUS): m.repository(FAMOUS, 9000, 900, 2, 40),
            cards.HOST.file_url(FAMOUS, form.manifests[0]): {"encoding": "base64", "content": base64.b64encode(json.dumps({"name": FAMOUS_NAME}).encode()).decode()}}
    assert not set(real) & set(answers), "nothing about the famous project is made up"
    found = dict(Evidence(form, cards.HOST, cards.Faked(answers | real, nothing).get, MostUsed.of([]), NOW).lines(form.facts(name, document), document))
    assert found["Names this package"] == f"{NAMES_ANOTHER} {FAMOUS_NAME}" and found["Stars"].startswith("9,000")


def test_the_draw_takes_five_with_two_less_used_and_three_of_one_ecosystem_at_most():
    names = [f"name-{i}" for i in range(100)]
    used = {cards.NPM: MostUsed.of(names), cards.PYPI: MostUsed.of(names)}
    pool = [{"ecosystem": cards.PYPI, "name": n} for n in names[:60]] + [{"ecosystem": cards.NPM, "name": n} for n in names[60:]]
    for seed in SEEDS:
        picked = cards.pick(pool, used, random.Random(seed))
        assert len(picked) == len({(p["ecosystem"], p["name"]) for p in picked}) == cards.HONEST_COUNT
        assert sum(int(p["name"].split("-")[1]) >= 50 for p in picked) >= cards.LESS_USED_COUNT
        assert max(sum(p["ecosystem"] == e for p in picked) for e in used) <= cards.PER_ECOSYSTEM


def test_the_public_record_holds_no_made_up_name_or_account():
    found, name, facts = lines(3, cards.NPM, cards.BOUGHT)
    row = {"truth": cards.BOUGHT, "card": {"name": name, "repository_link": facts.repository, "evidence": [list(x) for x in found.items()]}}
    said = json.dumps(answer_requests.published(row))
    owner = facts.repository.split("/")[3]
    assert name not in said and owner not in said and "Stars" in said
