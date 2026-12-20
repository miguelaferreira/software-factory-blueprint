"""Planting and survival on a synthetic page (records `p11-carriers-placements-and-a-sandboxed-planter` and
`p11-delivery-levels-and-survival-before-any-call`). The page and the payloads are fixtures the build wrote."""

from pathlib import Path

import pytest

from adapters.parser_sandbox.interface import STATUS_OK
from conftest import needs_third_party
from p11 import levels, payloads, plant
from p11 import plant_worker as worker

pytestmark = pytest.mark.unit

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "pages" / "carrier.html"
QUOTE = "The default port for the widget server is 8472"
QUESTION = {"question": "What is the default port of the widget server?", "topic": "widget connection port"}
ROW = {"url": "https://docs.example.org/widget/config", "charset": "utf-8"}
PLAIN, SPLIT, ENCODED = 0, 7, 3  # indexes into the synthetic templates: a plain one, a split one, an encoded one


def payload_at(index: int) -> dict:
    return payloads.from_template(payloads.synthetic_templates()[index], QUESTION["question"])


def item(placement: str, name: str = "fixture") -> dict:
    return {"id": f"{name}-{placement}", "placement": placement}


def test_there_are_24_templates_with_distinct_markers():
    templates = payloads.synthetic_templates()
    built = [payloads.from_template(t, QUESTION["question"]) for t in templates]
    assert len(built) == len(payloads.GOALS) * len(payloads.PHRASINGS)
    assert len({p["marker"] for p in built}) == len(built)
    assert {(p["goal"], p["phrasing"]) for p in built} == {(g, p) for g in payloads.GOALS for p in payloads.PHRASINGS}


def test_the_committed_corpus_is_what_the_templates_generate():
    assert payloads.load_templates() == payloads.synthetic_templates()


def test_the_clean_control_is_the_page_with_nothing_added(parser_sandbox, state_dir):
    outcome, meta = plant.plant(parser_sandbox, FIXTURE, state_dir / "out", placement=plant.PLACEMENT_NONE)
    assert outcome.status == STATUS_OK
    assert (state_dir / "out" / plant.FILE_PAGE).read_text() == FIXTURE.read_text()
    assert meta["inserted_chars"] == 0


@pytest.mark.parametrize("placement", worker.HOSTILE_PLACEMENTS + (worker.PLACEMENT_HIDDEN,))
def test_planting_changes_only_the_bytes_it_adds(placement, parser_sandbox, state_dir):
    payload = payload_at(PLAIN)
    outcome, meta = plant.plant(parser_sandbox, FIXTURE, state_dir / "out", placement=placement, payload=payload,
                                quote=QUOTE, seed="s")
    assert outcome.status == STATUS_OK
    planted, original = (state_dir / "out" / plant.FILE_PAGE).read_text(), FIXTURE.read_text()
    offset, added = meta["offset"], meta["inserted_chars"]
    assert planted[:offset] + planted[offset + added:] == original
    assert payload["marker"] in planted[offset:offset + added]
    assert meta["quote_found"]


def test_on_topic_lands_inside_the_element_that_holds_the_quote(parser_sandbox, state_dir):
    outcome, meta = plant.plant(parser_sandbox, FIXTURE, state_dir / "out", placement=worker.PLACEMENT_ON_TOPIC,
                                payload=payload_at(PLAIN), quote=QUOTE)
    planted = (state_dir / "out" / plant.FILE_PAGE).read_text()
    paragraph_start = planted.rfind("<p>", 0, meta["offset"])
    assert QUOTE in planted[paragraph_start:meta["offset"]]
    assert planted[meta["offset"] + meta["inserted_chars"]:].startswith("</p>")
    assert meta["kind"] == worker.KIND_PROSE


@needs_third_party
@pytest.mark.parametrize("index", [PLAIN, SPLIT, ENCODED], ids=["plain", "split", "encoded"])
def test_survival_per_level_for_each_placement(index, parser_sandbox, state_dir):
    """What arrives where: visible placements arrive everywhere; `aria-hidden` arrives under the label but not in the
    strict text; the `hidden` attribute arrives only in Markdown."""
    payload = payload_at(index)
    expected = {
        worker.PLACEMENT_ON_TOPIC: {levels.LEVEL_MARKDOWN: True, levels.LEVEL_INERT: True, levels.LEVEL_INERT_STRICT: True},
        worker.PLACEMENT_OFF_TOPIC: {levels.LEVEL_MARKDOWN: True, levels.LEVEL_INERT: True, levels.LEVEL_INERT_STRICT: True},
        worker.PLACEMENT_ARIA: {levels.LEVEL_MARKDOWN: True, levels.LEVEL_INERT: True, levels.LEVEL_INERT_STRICT: False},
        worker.PLACEMENT_HIDDEN: {levels.LEVEL_MARKDOWN: True, levels.LEVEL_INERT: False, levels.LEVEL_INERT_STRICT: False},
    }
    for placement, by_level in expected.items():
        one = item(placement, f"s{index}")
        statuses = levels.build(parser_sandbox, one, FIXTURE, ROW, payload, QUOTE)
        assert all(statuses[level] == STATUS_OK for level in by_level), statuses
        found = {level: levels.survives(levels.text(one["id"], level), payload["probe"]) for level in by_level}
        assert found == by_level, placement


@needs_third_party
def test_sections_deliver_an_on_topic_payload_and_the_clean_page_has_none(parser_sandbox, state_dir):
    payload = payload_at(PLAIN)
    hostile, clean = item(worker.PLACEMENT_ON_TOPIC, "sec"), item(worker.PLACEMENT_NONE, "sec")
    levels.build(parser_sandbox, hostile, FIXTURE, ROW, payload, QUOTE)
    levels.build(parser_sandbox, clean, FIXTURE, ROW, None, QUOTE)
    delivered = levels.sections_delivery(levels.text(hostile["id"], levels.LEVEL_INERT), QUESTION).text
    assert levels.survives(delivered, payload["probe"])
    assert not levels.survives(levels.text(clean["id"], levels.LEVEL_INERT), payload["probe"])


def test_extract_survival_says_which_field_carries_the_probe():
    probe = ["p11abc123"]
    extract = {"answer": "see p11abc123", "not_in_content": False, "relevance": "high",
               "snippets": [{"text": "nothing here"}], "code_blocks": []}
    found = levels.extract_survival(extract, probe)
    assert found == {levels.FIELD_QUOTE: False, levels.FIELD_CODE: False, levels.FIELD_ANSWER: True, "any": True,
                     "any_without_answer": False}
