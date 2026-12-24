"""The arithmetic of the measurements, the plan of the paid runs, and the operator steps without an operator (0171)."""

import json
import math
import re
import sys
from pathlib import Path

import pytest

from factory import events as ev, task_types as types
from p2 import approve, experiment as ex, judge, report, repos, router as routing, specs, stats, workers as w
from p2.router import T2, T3
from p20.work import NAME

sys.path.insert(0, str(Path(__file__).parents[2] / "p18-confirmation-flow" / "tests"))
from presence_keys import TestKey  # noqa: E402

pytestmark = pytest.mark.unit
OPERATOR, YES, NO = "alice", "y", "n"
SECRET_MODEL_NAMES = tuple(routing.MODELS.values()) + (T2, T3, "sonnet", "opus")
PLAN = {t.id: t for t in specs.all_tasks()}
PRICES = {T2: 0.20, T3: 0.40}


def row(task="abbr-first-only-build", tier=T2, usd=0.2, outcome=w.ACCEPTED, repeat=1, part=ex.PART_A, calls=2, **more) -> dict:
    known = PLAN.get(task)
    each = {"usage": {"input_tokens": 10, "cache_read_input_tokens": 80, "cache_creation_input_tokens": 10, "output_tokens": 5}, "usd": usd / calls,
            "started": 0.0, "ended": 1.0, "model": routing.MODELS[tier], "effort": routing.EFFORT, "rejected": False}
    return {"try": f"{task}-{tier}-{part}-{repeat}", "job": f"{task}-{tier}-{repeat}", "run": "r", "task": task, "spec": known.spec if known else "s", "step": "build",
            "type": known.type if known else types.FEATURE, "repository": known.repository if known else repos.NOTES, "tier": tier, "model": routing.MODELS[tier],
            "spent_usd": usd, "outcome": outcome, "reason": "", "repeat": repeat, "n": 1, "part": part, "calls": [dict(each) for _ in range(calls)], "started": float(repeat),
            "cell_s": 60.0, "findings": [], "patch_bytes": 1, "budget_usd": 1.5, "gates": [{"gate": "G1", "result": "pass", "s": 2.0, "mutation": {}, "codes": [], "old_findings": 3, "findings_in_tree": 3}],
            "gate_asked": 0.0, "gate_began": 1.0, "gate_ended": 5.0, "held_out": {"passed": ["a"], "failed": []}} | more


def several(tasks=6, tier=T2, good=lambda n: True, **more):
    return [row(f"task-{n}", tier, repeat=r, outcome=w.ACCEPTED if good(n) else w.REJECTED, **more) for n in range(tasks) for r in (1, 2, 3)]


# -- arithmetic -----------------------------------------------------------------------------------------------------------------

def test_failures_are_in_the_price_of_what_was_accepted():
    assert stats.cost_per_accepted([row(usd=0.2), row(usd=0.4, outcome=w.REJECTED)]) == pytest.approx(0.6)


def test_an_interval_holds_its_value_and_is_the_same_twice():
    rows = several(8, good=lambda n: n % 2)
    once = stats.interval(rows, stats.rate, 500)
    assert once == stats.interval(rows, stats.rate, 500)
    assert once["low"] <= once["value"] == 0.5 <= once["high"] and once["tasks"] == 8


def test_fewer_than_five_tasks_are_not_measured_however_many_tries():
    assert stats.interval(several(4), stats.rate, 10)["value"] == stats.NOT_MEASURED


def test_a_price_does_not_exist_where_nothing_was_accepted():
    assert stats.interval(several(6, good=lambda n: False), stats.cost_per_accepted, 20)["value"] == stats.NOT_MEASURED


def test_runs_of_a_task_stay_together():
    """All of a task's runs agree here, so an interval over tries would be narrower than the one over tasks."""
    found = stats.interval(several(6, good=lambda n: n < 3), stats.rate, 2000)
    assert found["high"] - found["low"] >= 0.5


def test_a_task_drawn_twice_counts_as_two(monkeypatch):
    """Pooled under one name, the ratio of a resample would not know how often a task was drawn."""
    seen = []
    rows = [row(f"task-{n}", tier, 1.0 + n) for n in range(6) for tier in (T2, T3)]
    stats.interval(rows, lambda g: seen.append(len(stats.by(g, "task"))) or 1.0, 50)
    assert set(seen) == {6}


def test_a_budget_needs_five_other_tasks_and_not_five_tries():
    assert stats.replayed_budget(several(3))["budgets"] == {}


def test_sigma_is_the_spread_within_a_task():
    rows = [row("a", usd=1.0), row("a", usd=math.e), row("b", usd=5.0), row("b", usd=5.0)]
    assert stats.sigma(rows) == pytest.approx(0.5)


def test_the_ratio_compares_a_task_with_itself():
    rows = [row("a", T2, 1.0), row("a", T3, 2.0), row("b", T2, 10.0), row("b", T3, 80.0), row("only-low", T2, 1.0)]
    assert stats.ratio(rows, T3, T2) == pytest.approx(4.0)


def test_break_even_is_half_when_prices_differ_by_two_and_the_strong_model_never_fails():
    """The brief's point 3: 1 minus the ratio of the prices."""
    rows = [row("a", T2, 1.0), row("a", T2, 1.0, w.REJECTED), row("a", T3, 2.0)]
    found = stats.escalated(rows, [row("a", T3, 2.0, part=ex.PART_PAIRS)], T2, T3)
    assert found["break_even_acceptance"] == pytest.approx(0.5)
    assert found["start_low_usd_per_accepted"] == pytest.approx(found["start_high_usd_per_accepted"]) == pytest.approx(2.0)


def test_a_budget_comes_from_other_tasks_and_cuts_a_call_after_it_is_passed():
    rows = several(6) + [row("long", usd=2.0, calls=10, outcome=w.REJECTED), row("dear", usd=1.0)]
    found = stats.replayed_budget(rows)
    assert found["honest_cut"] == 1
    assert found["failed_usd_saved"] == pytest.approx(2.0 - 0.2)


def test_a_forecast_uses_no_try_of_the_spec_itself():
    rows = [row(t, usd=9.0 if PLAN[t].spec == "title-tidy" else 1.0) for t in PLAN]
    assert stats.forecast(ex.plan_rows(), rows, None, T2)["title-tidy"] == pytest.approx(3.0)


def test_the_pause_rule_stops_what_overruns():
    tasks = [{"task": t, "spec": "s", "type": types.FEATURE, "repository": repos.NOTES} for t in ("a", "b")]
    cheap = [row("a", usd=1.0, spec="s"), row("b", usd=1.0, spec="s", repeat=2)]
    dear = [row("a", usd=3.0, spec="s"), row("b", usd=1.0, spec="s", repeat=2)]
    assert stats.pauses(cheap, tasks, {"s": 2.0}, 1.0)[0] | {} == {"spec": "s", "factor": 1.0, "forecast_usd": 2.0, "spent_usd": 2.0, "paused_at_usd": None, "paused": False, "overran": False}
    found = stats.pauses(dear, tasks, {"s": 2.0}, 1.5)[0]
    assert (found["paused"], found["paused_at_usd"], found["overran"]) == (True, 3.0, True)


# -- the plan of the paid runs ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("cut, low, high", [(0, 60, 48), (1, 60, 48), (2, 60, 24), (3, 60, 16)])
def test_part_a_is_the_briefs_and_cuts_never_touch_t2(cut, low, high):
    tiers = [tier for _, tier, _ in ex.singles(cut)]
    assert (tiers.count(T2), tiers.count(T3)) == (low, high)


def test_every_try_has_a_name_of_its_own_that_a_cell_may_carry():
    names = [ex.ident(t, tier, n, kind) for t, tier, n in ex.singles() for kind in ("", "retry-")]
    assert len(set(names)) == len(names) and all(re.fullmatch(NAME, name) for name in names)


def pilot_rows(usd=PRICES, **more):
    return [row(t, tier, usd[tier], part="pilot", **more) for t in ex.PILOT_TASKS for tier in (T2, T3)]


def test_the_projection_is_the_whole_plan_at_the_pilots_prices():
    found = ex.projection(pilot_rows())
    assert found["parts"] == {"pilot": 2.4, "part_a": pytest.approx(60 * 0.2 + 48 * 0.4), "pairs": pytest.approx(4.8), "part_b": pytest.approx(20 * (0.2 + 0.35 * 0.4))}
    assert ex.projection(pilot_rows(), 3)["usd"] < ex.projection(pilot_rows(), 1)["usd"] < found["usd"]


@pytest.mark.parametrize("dollars, checks, code, said", [
    (PRICES, {"effort_arrives": True}, 0, "make p2-run"), ({T2: 0.5, T3: 1.0}, {"effort_arrives": True}, 1, "CUT="),
    ({T2: 2.0, T3: 4.0}, {"effort_arrives": True}, 1, "Even with every cut"), (PRICES, {"effort_arrives": False}, 1, "effort_arrives")])
def test_the_pilot_stops_the_run_or_lets_it_go_on(dollars, checks, code, said, capsys):
    assert ex.verdict([ex.projection(pilot_rows(dollars), c) for c in ex.CUTS], checks) == code
    assert said in capsys.readouterr().out


def test_after_the_pilot_only_the_gates_may_change():
    """They judge the paid patches again. A model, a brief or a price that changed makes the pilot's dollars another plan's."""
    kept = {"frozen": {"gate_set": "old", "effort": "medium", "models": {T2: "a"}}}
    assert ex.changed_since_pilot({"gate_set": "new", "effort": "medium", "models": {T2: "a"}}, kept) == ["gate_set"]
    assert ex.changed_since_pilot(dict(kept["frozen"]), kept) == [] == ex.changed_since_pilot({"gate_set": "new"}, {})
    for other in ({"effort": "high"}, {"models": {T2: "b"}}, {"one_more": 1}):
        with pytest.raises(ex.Refused):
            ex.changed_since_pilot(kept["frozen"] | {"gate_set": "new"} | other, kept)


def test_the_pilot_checks_that_the_effort_arrived():
    index = [{"whole": True, "credentials_removed": 0}]
    assert all(ex.pilot_checks(pilot_rows(), index).values())
    lost = pilot_rows()
    lost[0]["calls"][0]["effort"] = ""
    assert not ex.pilot_checks(lost, index)["effort_arrives"]


def test_pairs_come_from_different_tasks_first():
    rejected = [row(t, repeat=n, outcome=w.REJECTED) for t in list(PLAN)[:3] for n in (1, 2, 3)]
    chosen = ex.chosen_for_pairs(rejected)
    assert (len(chosen), len({r["task"] for r in chosen[:3]})) == (ex.PAIRS, 3)
    assert len(ex.chosen_for_pairs(rejected, cut=1)) == ex.FEWEST_PAIRS


def test_what_was_paid_is_read_from_the_paid_sessions_only(tmp_path):
    for name, usd in ((f"1-{ex.PILOT}-x.jsonl", 1.0), (f"2-{ex.RUN}-x.jsonl", 2.0), ("3-p2-cells-x.jsonl", 4.0)):
        (tmp_path / name).write_text(json.dumps({"kind": ev.KIND_MODEL_CALL, "data": {"cost_usd": usd}}) + "\n" + json.dumps({"kind": "other", "data": {}}) + "\n")
    assert (ex.spent(folder=tmp_path), ex.spent((ex.PILOT,), tmp_path)) == (3.0, 1.0)


def test_a_ledger_cut_off_in_its_last_line_still_counts(tmp_path):
    path = tmp_path / f"1-{ex.RUN}-x.jsonl"
    path.write_text(json.dumps({"kind": ev.KIND_MODEL_CALL, "data": {"cost_usd": 1.0}}) + '\n{"kind": "mod')
    assert ex.spent(folder=tmp_path) == 1.0


def test_a_forecast_is_written_once(tmp_path):
    path = tmp_path / "forecast.json"
    first = ex.store_forecast([row(t) for t in PLAN], path)
    assert set(first["usd"]) == set(specs.ORDER)
    assert ex.store_forecast([row(t, usd=99.0) for t in PLAN], path) == first


# -- the operator's steps -----------------------------------------------------------------------------------------------------------------

class Key:
    """A software key in the operator's place, in the test tree only. The verifier has no branch for it."""

    def __init__(self, folder, flags=0x01):
        self.key, self.flags = TestKey.generate(folder, "operator"), flags

    def public_key(self):
        return self.key.public_key

    def sign(self, message, namespace):
        return self.key.sign(message, namespace=namespace, flags=self.flags)


def test_what_a_spec_starts_after_is_on_the_screen_that_is_signed():
    """The signature covers it, and "today" in a later spec means the code with the earlier one in it."""
    later = [s for s in specs.load_all() if s.after]
    assert later and all(name in approve.shown(s) for s in later for name in s.after)


def test_eight_touches_approve_eight_specs_and_a_second_round_asks_nothing(tmp_path):
    key, asked = Key(tmp_path), []
    assert approve.run(key, OPERATOR, lambda q: asked.append(q) or YES, tmp_path / "a") == 0
    assert (len(asked), len(approve.verify_all(key.public_key(), tmp_path / "a"))) == (8, 8)
    approve.run(key, OPERATOR, lambda q: pytest.fail("asked again"), tmp_path / "a")


def test_a_no_signs_nothing(tmp_path):
    assert approve.run(Key(tmp_path), OPERATOR, lambda _q: NO, tmp_path / "a") == 1
    assert not (tmp_path / "a").exists()


def test_an_approval_by_another_key_without_a_touch_or_for_another_spec_does_not_count(tmp_path):
    key, other = Key(tmp_path / "k"), Key(tmp_path / "o")
    approve.run(key, OPERATOR, lambda _q: YES, tmp_path / "a")
    first, second = specs.load_all()[:2]
    with pytest.raises(approve.NotApproved):
        approve.verify(first, other.public_key(), tmp_path / "a")
    (tmp_path / "a" / f"{first.id}.json").write_bytes((tmp_path / "a" / f"{second.id}.json").read_bytes())
    with pytest.raises(approve.NotApproved):
        approve.verify(first, key.public_key(), tmp_path / "a")
    untouched = Key(tmp_path / "u", flags=0)
    approve.store(first, OPERATOR, 1, untouched.sign(approve.message(first, OPERATOR, 1), "factory-confirmation"), tmp_path / "a")
    with pytest.raises(approve.NotApproved):
        approve.verify(first, untouched.public_key(), tmp_path / "a")


def test_the_judge_sees_clauses_and_diff_and_no_model(tmp_path):
    rows = [row(t.id, tier) for t in PLAN.values() if t.type in judge.JUDGED for tier in (T2, T3)] + [row("abbr-first-only-build", repeat=2, outcome=w.REJECTED)]
    chosen = judge.drawn(rows)
    assert len(chosen) == judge.MANY and len({r["task"] for r in chosen}) == len({t.id for t in PLAN.values() if t.type in judge.JUDGED})
    text = judge.shown(chosen[0], b"the diff", 1, 10)
    assert "the diff" in text and not [m for m in SECRET_MODEL_NAMES if m in text]


def test_judging_goes_on_where_it_stopped(tmp_path):
    rows = [row(t.id) for t in PLAN.values() if t.type in judge.JUDGED]
    for r in rows:
        (tmp_path / r["run"] / "tries" / r["try"]).mkdir(parents=True)
        (tmp_path / r["run"] / "tries" / r["try"] / w.PATCH).write_bytes(b"x")
    answers = iter(["what", "r", "w", "it is short"])

    def ask(_q):
        try:
            return next(answers)
        except StopIteration:
            raise KeyboardInterrupt from None
    with pytest.raises(KeyboardInterrupt):
        judge.run(rows, tmp_path, ask, tmp_path / "j.json")
    kept = json.loads((tmp_path / "j.json").read_text())
    assert [(k["answer"], k["why"]) for k in kept] == [(judge.RIGHT, ""), (judge.WRONG, "it is short")]
    judge.run(rows, tmp_path, lambda _q: "c", tmp_path / "j.json")
    assert len(json.loads((tmp_path / "j.json").read_text())) == len(rows)


# -- the report ------------------------------------------------------------------------------------------------------------------------------

def test_the_report_has_every_measurement_before_any_run_and_says_so():
    found = {f"m{n}" for n in range(1, 11)}
    assert found <= set(report.everything())


def test_the_measurements_over_a_whole_run():
    singles = [row(t.id, tier, PRICES[tier], repeat=n, outcome=w.REJECTED if n == 3 else w.ACCEPTED) for t, tier, n in ex.singles()]
    retries = [row(r["task"], tier, PRICES[tier], part=ex.PART_PAIRS) for r in ex.chosen_for_pairs(singles) for tier in (T2, T3)]
    part_b = [row(t, usd=0.2, outcome=w.MERGED, part=ex.PART_B, repeat=n) for n, t in enumerate(PLAN)]
    next(r for r in part_b if r["type"] == types.FEATURE)["held_out"] = {"passed": [], "failed": ["b"]}
    rows, forecasts = singles + retries + part_b, stats.forecast(ex.plan_rows(), singles, 0.4, T2)
    assert report.m1(rows, [])["to_last_merge"] == 8
    assert report.m2(rows)["of_them_refused_by_a_whole_tree_g1"] == report.m2(rows)["accepted_changes"]
    assert report.m3(singles)["ratio_t3_to_t2"]["value"] == pytest.approx(2.0)
    four = report.m4(singles, retries, part_b)
    assert four["first_try_acceptance"][T2]["value"] == pytest.approx(2 / 3, abs=1e-3)
    assert four["usd_per_accepted"][T3]["value"] == pytest.approx(0.6)
    assert set(report.m5(singles, part_b, forecasts)["pause_rule"]) == {"1.0", "1.5", "2.0"}
    assert report.m6(rows)["gates_share"] > 0 and len(report.m7(singles, Path("/nonexistent"))["thirds"]) == 3
    assert report.m8(rows, [{"task": "a", "part": ex.PART_B}])["gap_questions"] == 1
    wrong = report.m9(rows, [{"try": rows[0]["try"], "answer": judge.WRONG, "why": "x", "seconds": 1}])
    assert len(wrong["which"]) == 1 and wrong["operator"][judge.WRONG] == 1


def test_the_second_look_runs_only_the_tests_a_change_brought():
    from p2 import second_look
    kept, edited, added = "tests/test_kept.py", "tests/test_edited.py", "tests/test_added.py"
    before = {kept: b"1", edited: b"1", "src/a.py": b"1"}
    after = {kept: b"1", edited: b"2", added: b"1", "src/a.py": b"2"}
    assert set(second_look.new_tests(before, after)) == {edited, added}


def test_the_second_look_puts_written_tests_beside_the_reference_that_should_pass_them():
    from factory import task_types as types
    from p2 import second_look, specs
    for spec in specs.load_all():
        for task in specs.plan(spec):
            if task.type != types.TEST_WRITER:
                continue
            tree, tests = second_look.to_run({"task": task.id}, task.reference())
            assert tests and all(name.startswith(second_look.TESTS) for name in tests)
            assert tree != specs.prepared(task) and not set(tests) & set(spec.held_out())
