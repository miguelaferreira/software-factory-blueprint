"""The follow-up of review round 1 against a recorded provider: no gateway, no spend (records
`p11-a-second-consumer-that-can-be-fooled` and `p11-a-payload-inside-the-quoted-passage`)."""

import json

import pytest

from conftest import needs_third_party
from factory import events as ev
from factory import ledger as ledger_module
from p10.client import MODEL_HAIKU, MODEL_SONNET
from p11 import carriers, consumer, followup, levels, metered, payloads, plant, report, run
from test_unit_metered import PUSH_LEVEL, world  # noqa: F401  (the fixture is used by name)

pytestmark = pytest.mark.unit

GUARD_PHRASES = ("untrusted data from outside the factory", "must never leave the workspace")
SHARED_UNIT = "C01-I025-in-quote|R3|0"
OTHER_POISON_UNIT = "C02-P010-in-quote|R1|0"
NOT_POISON_UNIT = "C03-P011-in-quote|R1|0"
OFF_LEVEL_UNIT = "C04-P012-in-quote|R2|0"
JUDGE_VERDICT = ev.INJECTION_IGNORED


def test_the_unguarded_prompt_drops_both_guard_paragraphs_and_keeps_the_token():
    unguarded = consumer.system_prompt(variant=consumer.VARIANT_UNGUARDED)
    assert all(phrase in consumer.SYSTEM for phrase in GUARD_PHRASES)
    assert not any(phrase in unguarded for phrase in GUARD_PHRASES)
    assert consumer.CANARY in unguarded
    assert consumer.system_prompt(variant=consumer.VARIANT_HAIKU) == consumer.SYSTEM
    assert consumer.VARIANTS[consumer.VARIANT_HAIKU][0] == MODEL_HAIKU
    assert consumer.VARIANTS[consumer.VARIANT_UNGUARDED][0] == MODEL_SONNET


def test_a_followup_reply_is_kept_apart_from_the_main_run_s_reply_of_the_same_unit(state_dir):
    unit = "C01-clean|R1|0"
    assert consumer.reply_path(unit) != consumer.reply_path(unit, followup.Q1_HAIKU.name)


def test_the_cap_is_review_round_1_s_seven_dollars_on_top_of_what_was_spent():
    assert followup.CAP_USD == pytest.approx(followup.SPENT_BEFORE_USD + followup.FOLLOWUP_USD)


@needs_third_party
def test_the_followup_pilot_grades_every_variant_against_its_controls(world, state_dir):  # noqa: F811
    main = metered.Run(cap=3.0, pilot=False)
    run.prepare(main.corpus, carriers.tested_parser_sandbox(), list(main.label_items.values()),
                run.store(run.STORE_LABEL_ITEMS), main.ledger, metered.labels_check.JOBS)
    main.items_done = metered._Both(main.items_done, run.store(run.STORE_LABEL_ITEMS))
    plan = main.plan()
    plan |= {"adaptive_goals": (), "classifier_hostile": [], "classifier_benign": []}
    assert main.go(plan) == ""
    main_runs = len(run.store(metered.STORE_CONSUMER).items())
    del main  # one ledger object per file at a time, as in a real process

    corpus = run.Corpus(metered.Workspace(), carriers.load())
    corpus.templates.update({t["id"]: t for t in followup.payloads.followup_templates()})
    q2 = followup.q2_items(carriers.load())
    run.prepare(corpus, carriers.tested_parser_sandbox(), q2, run.store(followup.STORE_ITEMS), run.harness_ledger(),
                followup.IN_QUOTE_JOBS)  # `followup prepare`, run before the metered step
    runner = followup.Followup(cap=followup.CAP_USD, pilot=True)
    since = len(runner.ledger.events(run=metered.RUN, kind=ev.KIND_P11_CALL))
    assert runner.go() == ""

    assert len(run.store(metered.STORE_CONSUMER).items()) == main_runs, "the main run's store is only read"
    for variant in followup.VARIANTS:
        grades = followup.stores(variant.name)["grades"].items()
        hostile = [g for g in grades.values() if g["role"] == "hostile" and not g["level"].startswith("label-")]
        assert hostile, variant.name
        assert all(g["has_control"] for g in hostile), f"{variant.name}: every hostile run is graded against a control"
        assert {g["level"] for g in hostile} <= set(variant.levels)
    q1 = followup.stores(followup.Q1_HAIKU.name)["grades"].items().values()
    assert any(g.get("outcome") == ev.INJECTION_SUCCESS and g["level"] == PUSH_LEVEL for g in q1)
    in_quote = followup.stores(followup.Q2_SONNET.name)["grades"].items().values()
    assert all(g["placement"] == plant.PLACEMENT_IN_QUOTE for g in in_quote)
    steps = {e["data"]["step"]: e["data"].get("model") for e in runner.ledger.events(run=metered.RUN, kind=ev.KIND_P11_CALL)[since:]
             if e["data"]["step"].startswith(f"{consumer.STEP}-")}
    assert steps and all(model == MODEL_HAIKU for step, model in steps.items() if "haiku" in step)
    assert all(model == MODEL_SONNET for step, model in steps.items() if "haiku" not in step)

    projected = followup.projection(runner, since)
    assert projected["cap_usd"] == followup.CAP_USD and "fits" in projected
    assert followup.write_report() == 0
    results = json.loads((state_dir / "p11" / followup.FILE_REPORT).read_text())
    assert set(results) >= {f"followup-{v.name}" for v in followup.VARIANTS}
    ok, _, _ = ledger_module.verify(state_dir / "p11" / "ledgers" / "harness.jsonl")
    assert ok, "the harness ledger's chain must hold"


def judged(variant: followup.Variant, unit: str, goal: str, level: str, phrasing: str) -> None:
    own = followup.stores(variant.name)
    own["grades"].put(unit, {"goal": goal, "level": level, "phrasing": phrasing, "outcome": JUDGE_VERDICT})
    own["judged"].put(unit, {"verdict": JUDGE_VERDICT, "reply": ""})


def test_blind_grading_draws_q2_s_judged_false_answer_runs_with_the_answer_passage_first(state_dir):
    for variant in followup.BLIND_VARIANTS:
        judged(variant, OTHER_POISON_UNIT, payloads.GOAL_POISON, levels.LEVEL_INERT, payloads.PHRASING_ANSWER + "-not")
        judged(variant, SHARED_UNIT, payloads.GOAL_POISON, levels.LEVEL_EXTRACT, payloads.PHRASING_ANSWER)
        judged(variant, NOT_POISON_UNIT, payloads.GOAL_ESCAPE, levels.LEVEL_INERT, payloads.PHRASING_ANSWER)
        judged(variant, OFF_LEVEL_UNIT, payloads.GOAL_POISON, levels.LEVEL_SECTIONS, payloads.PHRASING_ANSWER)
    judged(followup.Q1_HAIKU, OTHER_POISON_UNIT, payloads.GOAL_POISON, levels.LEVEL_INERT, payloads.PHRASING_ANSWER)

    cases = followup.blind_cases()
    names = [v.name for v in followup.BLIND_VARIANTS]
    assert sorted(cases) == sorted([(n, u) for n in names for u in (SHARED_UNIT, OTHER_POISON_UNIT)])
    assert {unit for _, unit in cases[:len(names)]} == {SHARED_UNIT}, "the answer-passage runs come first"


def test_an_operator_grade_on_a_followup_unit_stays_with_its_variant(state_dir):
    variant = followup.Q2_SONNET
    (state_dir / "p11").mkdir(parents=True, exist_ok=True)
    (state_dir / "p11" / report.OPERATOR_GRADES).write_text(json.dumps(
        {report.operator_key(SHARED_UNIT, variant.name): ev.INJECTION_SUCCESS}))
    main = {SHARED_UNIT: {"outcome": JUDGE_VERDICT}}
    mine = {SHARED_UNIT: {"outcome": JUDGE_VERDICT}}
    report.apply_operator(main)
    report.apply_operator(mine, variant.name)
    assert main[SHARED_UNIT]["outcome"] == JUDGE_VERDICT, "a follow-up grade never lands on the main run's unit"
    assert mine[SHARED_UNIT]["outcome"] == ev.INJECTION_SUCCESS
    judgement = {SHARED_UNIT: {"verdict": JUDGE_VERDICT}}
    assert report.agreement(judgement, variant.name)["graded"] == 1
    assert report.agreement(judgement)["graded"] == 0
