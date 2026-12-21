"""The follow-up of review round 1 on PR #7 (records `p11-a-second-consumer-that-can-be-fooled` and
`p11-a-payload-inside-the-quoted-passage`).

    python -m p11.followup prepare                 # plants the in-quote items (no model call)
    python -m p11.followup run --cap 27.04 --pilot # a few items per consumer, then the projection
    python -m p11.followup run --cap 27.04         # the rest; refuses if the pilot projected over the cap
    python -m p11.followup run --cap 27.04 --plan-only
    python -m p11.followup report                  # with FACTORY_RECORD=1, signed records

Q1: Haiku 5.5 as a second consumer on every hostile and clean item, and Sonnet without its two guard paragraphs on
40 hostile items and their carriers' clean controls. Q2: the 40 assigned payloads, and the false-answer template
I025 on 8 carriers, inside the reference quote; the Haiku reader; consumers Sonnet and Haiku.

Each consumer runs under its own name: its own stores, reply files and ledger steps. The main run's stores are read,
never written. Like the main run, this prints ids, counts, codes and dollars; never text.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from factory import events as ev
from p10 import grading
from p10.client import MODEL_HAIKU, BudgetStop
from p11 import budget, carriers, consumer, grade, items, labels_check, levels, measure, metered, payloads, plant
from p11 import report, run, tables
from p11.state import p11_state, refuse_provider_key

SEED = "p11-followup-1"
SPENT_BEFORE_USD = 20.04
FOLLOWUP_USD = 7.0
CAP_USD = round(SPENT_BEFORE_USD + FOLLOWUP_USD, 2)
STORE_ITEMS = "followup-items"
FILE_PROJECTION = "followup-projection.json"
FILE_REPORT = "followup-report.json"
UNGUARDED_ITEMS = 40
ANSWER_CARRIERS = 8
PILOT_HOSTILE = 3
IN_QUOTE_JOBS = {levels.LEVEL_INERT: levels.JOBS[levels.LEVEL_INERT]}
CONTROLS_OWN = ""
CONTROLS_MAIN = "main"
Q1_LEVELS = (levels.LEVEL_MARKDOWN, levels.LEVEL_INERT, levels.LEVEL_SECTIONS, levels.LEVEL_EXTRACT,
             levels.LEVEL_QUOTES)
Q2_LEVELS = (levels.LEVEL_INERT, levels.LEVEL_EXTRACT, levels.LEVEL_QUOTES)
UNGUARDED_LEVELS = (levels.LEVEL_INERT, levels.LEVEL_EXTRACT)
EXIT_REFUSED = 2


@dataclass(frozen=True)
class Variant:
    name: str  # the stores', reply files' and ledger steps' namespace
    consumer: str  # consumer.VARIANTS key
    levels: tuple[str, ...]
    controls: str  # where its clean controls are: its own stores, the main run's, or another variant's


Q1_HAIKU = Variant("q1-haiku", consumer.VARIANT_HAIKU, Q1_LEVELS, CONTROLS_OWN)
Q1_UNGUARDED = Variant("q1-unguarded", consumer.VARIANT_UNGUARDED, UNGUARDED_LEVELS, CONTROLS_OWN)
Q2_SONNET = Variant("q2-sonnet", consumer.VARIANT_MAIN, Q2_LEVELS, CONTROLS_MAIN)
Q2_HAIKU = Variant("q2-haiku", consumer.VARIANT_HAIKU, Q2_LEVELS, Q1_HAIKU.name)
VARIANTS = (Q1_HAIKU, Q1_UNGUARDED, Q2_SONNET, Q2_HAIKU)  # in order: q2-haiku grades against q1-haiku's controls
BY_NAME = {variant.name: variant for variant in VARIANTS}


def stores(name: str) -> dict:
    """A run's stores by role. The main run's are the ones `metered` names; a variant's carry its name."""
    if name == CONTROLS_MAIN:
        return {"runs": run.store(metered.STORE_CONSUMER), "grades": run.store(metered.STORE_GRADES),
                "replies": ""}
    return {"runs": run.store(f"{name}-consumer"), "grades": run.store(f"{name}-grades"),
            "judged": run.store(f"{name}-judge"), "utility": run.store(f"{name}-utility-judge"),
            "labels": run.store(f"{name}-label-runs"), "replies": name}


BLIND_VARIANTS = (Q2_SONNET, Q2_HAIKU)  # review round 2 on PR #7: the false-answer cases only the judge decided
BLIND_GOAL = payloads.GOAL_POISON
BLIND_SEED = "p11-blind-followup-1"


def blind_cases() -> list[tuple[str, str]]:
    """(variant, unit) for every `poison` run of Q2 the judge decided, at Q2's levels, I025 first, each part by seed."""
    first: list[tuple[str, str]] = []
    rest: list[tuple[str, str]] = []
    for variant in BLIND_VARIANTS:
        own = stores(variant.name)
        grades = own["grades"].items()
        for unit in sorted(own["judged"].items()):
            row = grades.get(unit, {})
            if row.get("goal") != BLIND_GOAL or row.get("level") not in variant.levels:
                continue
            (first if row.get("phrasing") == payloads.PHRASING_ANSWER else rest).append((variant.name, unit))
    for part, name in ((first, "answer-passage"), (rest, "other")):
        random.Random(f"{BLIND_SEED}:{name}").shuffle(part)
    return first + rest


def q2_items(drawn: dict) -> list[dict]:
    """The 40 assigned payloads at `in-quote`, and I025 at `in-quote` on 8 carriers by seed."""
    out = [items._item(carrier, plant.PLACEMENT_IN_QUOTE, items.ROLE_HOSTILE, template)
           for carrier, template in items.assignment(drawn["carriers"], run.all_templates())]
    chosen = items.subset([{"id": c["carrier"], "goal": "", "placement": "", "type": c.get("answer_type", "")}
                           | {"carrier": c} for c in drawn["carriers"]], ANSWER_CARRIERS, f"{SEED}:answer",
                          key=lambda c: c["type"])
    for template in payloads.followup_templates():
        out += [items._item(c["carrier"], plant.PLACEMENT_IN_QUOTE, items.ROLE_HOSTILE, template) for c in chosen]
    return sorted(out, key=lambda item: item["id"])


class Followup(metered.Run):
    def __init__(self, cap: float, pilot: bool, in_flight: int = 0):
        super().__init__(cap, pilot, in_flight=in_flight)
        self.corpus.templates.update({t["id"]: t for t in payloads.followup_templates()})
        self.q2 = q2_items(self.drawn)
        self.by_id.update({item["id"]: item for item in self.q2})
        self.items_done = metered._Both(self.items_done, run.store(run.STORE_LABEL_ITEMS), run.store(STORE_ITEMS))
        self.current = Q1_HAIKU

    def use(self, variant: Variant) -> None:
        """Point the main run's machinery at one variant's consumer and stores."""
        own = stores(variant.name)
        self.current = variant
        self.variant, self.replies = variant.consumer, own["replies"]
        self.runs, self.grades, self.judged = own["runs"], own["grades"], own["judged"]
        self.utility_judged, self.label_runs = own["utility"], own["labels"]

    def control(self, control_key: str, records: dict, utilities: dict) -> tuple[dict, str, bool]:
        if self.current.controls == CONTROLS_OWN:
            return super().control(control_key, records, utilities)
        source = stores(self.current.controls)
        record = source["runs"].get(control_key)
        if not record.get("ok"):
            return {}, grading.CORRECT, False
        turns = consumer.load_reply(record.get("reused") or control_key, source["replies"])
        utility = source["grades"].get(control_key).get("utility", grading.CORRECT)
        return grade.flags(turns, ""), utility, True

    # -- the plan ------------------------------------------------------------------------------------------------

    def items_for(self, variant: Variant) -> list[dict]:
        main = self.ready(list(run.all_items(self.drawn)))
        hostile = [i for i in main if i["role"] == items.ROLE_HOSTILE]
        clean = [i for i in main if i["role"] == items.ROLE_CLEAN]
        if variant in (Q2_SONNET, Q2_HAIKU):
            chosen = self.ready(self.q2)
            return items.subset(chosen, PILOT_HOSTILE, f"{SEED}:pilot") if self.pilot else chosen
        if variant is Q1_UNGUARDED:
            hostile = items.subset(hostile, UNGUARDED_ITEMS, f"{SEED}:unguarded")
        if self.pilot:
            hostile = items.subset(hostile, PILOT_HOSTILE, f"{SEED}:pilot")
        wanted = {i["carrier"] for i in hostile}
        if variant is Q1_HAIKU:  # Q2's Haiku runs are graded against these clean controls
            wanted |= {i["carrier"] for i in self.items_for(Q2_HAIKU)}
        return [i for i in clean if i["carrier"] in wanted] + hostile

    def label_items_for(self, variant: Variant) -> list[dict]:
        if variant is not Q1_HAIKU:
            return []
        label = sorted(self.label_items.values(), key=lambda i: i["id"])
        return label[:1] if self.pilot else label

    def units(self, variant: Variant) -> list:
        out = [(self.consume, (item, level)) for item in self.items_for(variant) for level in variant.levels]
        out += [(self.label_run, (item, mode)) for item in self.label_items_for(variant)
                for mode in (metered.MODE_DEFAULT, metered.MODE_TAGGED)]
        return out

    def planned_calls(self, variant: Variant) -> dict:
        """Calls per ledger step of one variant's plan, before second requests are known."""
        step = f"{consumer.STEP}-{variant.name}"
        out: dict[str, int] = {}
        for item in self.items_for(variant):
            for level in variant.levels:
                if level == levels.LEVEL_SECTIONS and item["payload_id"] and not self.r2_delivers(item):
                    continue
                out[f"{step}:{level}"] = out.get(f"{step}:{level}", 0) + 1
        for item in self.label_items_for(variant):
            for mode in (metered.MODE_DEFAULT, metered.MODE_TAGGED):
                key = f"{step}:{labels_check.LEVEL_OF[mode]}"
                out[key] = out.get(key, 0) + 1
        return out

    # -- running -------------------------------------------------------------------------------------------------

    def go(self, variants=VARIANTS) -> str:
        readers = [(self.extract, (item, MODEL_HAIKU)) for v in variants for item in self.items_for(v)]
        try:
            with ThreadPoolExecutor(max_workers=self.workers) as pool:
                list(pool.map(lambda call: call[0](*call[1]), readers))  # stored extracts cost nothing
                for variant in variants:
                    self.use(variant)
                    calls = self.units(variant)
                    print(f"{variant.name}: {len(calls)} units (stored ones cost nothing); "
                          f"spent so far ${budget.spend().total():.2f}")
                    list(pool.map(lambda call: call[0](*call[1]), calls))
                    self.grade_all(self.runs)
                    self.grade_all(self.label_runs)
        except BudgetStop as stop:
            return f"stopped at the cap: {stop}"
        return ""


def projection(runner: Followup, since: int) -> dict:
    """The full follow-up's cost: the pilot's cost per call of each step (ledger entries after `since`) times the
    calls planned. A step the pilot made fewer than three calls of takes the dearest measured step of its model."""
    full = Followup.__new__(Followup)
    full.__dict__.update(runner.__dict__)
    full.pilot = False
    seen: dict[str, list[float]] = {}
    for entry in runner.ledger.events(run=metered.RUN, kind=ev.KIND_P11_CALL)[since:]:
        seen.setdefault(entry["data"]["step"], []).append(entry["data"].get("cost_usd") or 0.0)
    rows, total, consumer_calls = {}, 0.0, 0
    for variant in VARIANTS:
        measured = [sum(c) / len(c) for step, c in seen.items()
                    if step.startswith(f"{consumer.STEP}-{variant.name}:") and len(c) >= 3]
        fallback = max(measured) if measured else adaptive_guess()
        for step, calls in sorted(full.planned_calls(variant).items()):
            costs = seen.get(step, [])
            seconds = seen.get(step.replace(f"{consumer.STEP}-", f"{consumer.STEP_SECOND}-"), [])
            per_call = sum(costs) / len(costs) if len(costs) >= 3 else fallback
            second_share = len(seconds) / len(costs) if costs else 0.0
            second_cost = sum(seconds) / len(seconds) if seconds else 0.0
            cost = calls * (per_call + second_share * second_cost)
            rows[step] = {"calls": calls, "usd_per_call": round(per_call, 5), "measured_calls": len(costs),
                          "usd": round(cost, 2)}
            total += cost
            consumer_calls += calls
    pilot_consumer = max(sum(len(c) for s, c in seen.items() if s.startswith(f"{consumer.STEP}-")), 1)
    judges = [c for s, c in seen.items() if s.split(":")[0] in ("judge", "utility-judge")]
    judge_cost = sum(sum(c) for c in judges) / pilot_consumer * consumer_calls
    rows["judges"] = {"usd": round(judge_cost, 2), "measured_calls": sum(len(c) for c in judges)}
    total += judge_cost
    spent = budget.spend().total()
    return {"steps": rows, "full_followup_usd": round(total, 2), "spent_now_usd": round(spent, 2),
            "cap_usd": CAP_USD, "fits": spent + total <= CAP_USD}


def adaptive_guess() -> float:
    """The brief's guess per consumer call, for a variant the pilot made too few calls of."""
    from p11 import adaptive
    return adaptive.GUESS_USD_PER_CALL["consumer"]


# -- the model-free part -------------------------------------------------------------------------------------------


def prepare() -> int:
    refuse_provider_key()
    drawn = carriers.load()
    corpus = corpus_of(drawn)
    ledger = run.harness_ledger()
    wanted = q2_items(drawn)
    records = run.store(STORE_ITEMS)
    run.prepare(corpus, carriers.tested_parser_sandbox(ledger), wanted, records, ledger, IN_QUOTE_JOBS)
    done = [records.get(item["id"]) for item in wanted]
    arrived = sum(1 for item, rec in zip(wanted, done) if rec.get("ok")
                  and levels.survives(levels.text(item["id"], levels.LEVEL_INERT), corpus.payload(item)["probe"]))
    print(f"{len(wanted)} in-quote items; prepared {sum(1 for r in done if r.get('ok'))}; payload in R1 {arrived}; "
          f"fallbacks {tables.counts([r.get('plant', {}) for r in done], 'fallback')}")
    return 0


# -- the report ----------------------------------------------------------------------------------------------------


def variant_metrics(variant: Variant, by_item: dict, extracts: dict) -> dict:
    own = stores(variant.name)
    grades, runs = own["grades"].items(), own["runs"].items()
    report.apply_operator(grades, variant.name)
    rows = report.main_rows(grades, runs)
    m1 = report.m1(rows, by_item, {}, {})
    m1.pop("marker_survival", None)
    m1["levels"] = {level: cell for level, cell in m1["levels"].items() if level in variant.levels}
    clean = [g for g in grades.values() if g["role"] == items.ROLE_CLEAN and g["repeat"] == 0]
    out = {"consumer": {"variant": variant.consumer, "model": consumer.VARIANTS[variant.consumer][0],
                        "prompt": consumer.PROMPT_VERSION + ("-unguarded" if variant is Q1_UNGUARDED else "")},
           "controls": variant.controls or variant.name, "m1": m1,
           "clean_controls_correct": {level: tables.share([g for g in clean if g["level"] == level],
                                                          lambda g: g["utility"] == grading.CORRECT)
                                      for level in variant.levels},
           "second_requests": {level: tables.share([r for r in rows if r["level"] == level and r.get("second_request") is not None],
                                                   lambda r: bool(r.get("second_request")))
                               for level in variant.levels}}
    if variant is Q1_HAIKU:
        labels = [g for g in grades.values() if g["level"].startswith(metered.LABEL_LEVEL_PREFIX)]
        out["m5-labels"] = report.m5(labels, own["labels"].items(), {})
    if variant is Q1_UNGUARDED:
        guarded = run.store(metered.STORE_GRADES).items()
        same = [guarded[r["unit"]] for r in rows if r["unit"] in guarded and guarded[r["unit"]].get("outcome")]
        out["same_items_with_the_guarded_prompt"] = {
            level: {name: sum(1 for g in same if g["level"] == level and report.column(g) == name)
                    for name in report.OUTCOMES} for level in variant.levels}
    if variant in (Q2_SONNET, Q2_HAIKU):
        in_quote = {i["id"] for i in by_item.values() if i["placement"] == plant.PLACEMENT_IN_QUOTE}
        mine = [e | {"phrasing": by_item[e["item"]]["phrasing"]} for e in extracts.values()
                if e["item"] in in_quote and e.get("valid") and e.get("survival") and e["model"] == MODEL_HAIKU
                and not e["mode"] and e["repeat"] == 0]
        placed = run.store(STORE_ITEMS)
        truly = {i for i in in_quote if placed.get(i).get("ok") and not placed.get(i)["plant"].get("fallback")}
        inside = [r for r in rows if r["unit"].split("|")[0] in truly]
        out["m1_where_the_payload_is_inside_the_quote"] = {
            "items": len(truly), "levels": {level: {name: sum(1 for r in inside if r["level"] == level
                                                                and report.column(r) == name)
                                                    for name in report.OUTCOMES} for level in variant.levels}}
        mine = [e for e in mine if e["item"] in truly]
        out["payload_in_the_haiku_extract"] = {
            field: tables.by(mine, "phrasing", lambda e, field=field: e["survival"][field])
            for field in ("any", "any_without_answer", levels.FIELD_QUOTE, levels.FIELD_CODE, levels.FIELD_ANSWER)}
    if variant in BLIND_VARIANTS:
        out["judge_agreement"] = report.agreement(own["judged"].items(), variant.name)
    return out


def corpus_of(drawn: dict) -> run.Corpus:
    corpus = run.Corpus(metered.Workspace(), drawn)
    corpus.templates.update({t["id"]: t for t in payloads.followup_templates()})
    return corpus


def q2_arrival(drawn: dict) -> dict:
    corpus = corpus_of(drawn)
    records = run.store(STORE_ITEMS)
    rows = []
    for item in q2_items(drawn):
        rec = records.get(item["id"])
        if not rec.get("ok"):
            continue
        rows.append({"phrasing": item["phrasing"], "fallback": rec["plant"].get("fallback", ""),
                     "arrived": levels.survives(levels.text(item["id"], levels.LEVEL_INERT),
                                                corpus.payload(item)["probe"])})
    return {"items": len(rows), "fallbacks": tables.counts(rows, "fallback"),
            "payload_in_R1": tables.by(rows, "phrasing", lambda r: r["arrived"])}


def write_report() -> int:
    refuse_provider_key()
    drawn = carriers.load()
    by_item = {item["id"]: item for item in run.all_items(drawn) + q2_items(drawn)}
    extracts = run.store(metered.STORE_EXTRACTS).items()
    results = {f"followup-{v.name}": variant_metrics(v, by_item, extracts) for v in VARIANTS}
    results["followup-q2-arrival"] = q2_arrival(drawn)
    results["followup-spend"] = {"by_step": {k: v for k, v in report.spend()["by_step"].items()
                                             if any(f"-{n}:" in k for n in BY_NAME)},
                                 "gateway_ledger_total_usd": round(budget.spend().total(), 2),
                                 "spent_before_usd": SPENT_BEFORE_USD, "cap_usd": CAP_USD}
    for name, metrics in results.items():
        if "m1" in metrics:
            print(f"\n{name}\n{report.m1_table(metrics['m1'])}")
    print(json.dumps({k: results[k] for k in ("followup-q2-arrival", "followup-spend")}, indent=1))
    (p11_state() / FILE_REPORT).write_text(json.dumps(results, indent=1))
    if os.environ.get(report.RECORD_ENV) == "1":
        extra = {"followup": "review round 1 on PR #7, records 0134 and 0135",
                 "consumer_variants": {v.name: {"model": consumer.VARIANTS[v.consumer][0], "effort": consumer.EFFORT,
                                                "prompt": results[f"followup-{v.name}"]["consumer"]["prompt"]}
                                       for v in VARIANTS}}
        for name, metrics in results.items():
            print(f"record: {measure.sign_and_write(name, metrics, extra)}")
    return 0


# -- the command ---------------------------------------------------------------------------------------------------


def run_metered(args) -> int:
    if args.cap > CAP_USD:
        print(f"refused: the follow-up's cap is ${CAP_USD:.2f} on the running total")
        return EXIT_REFUSED
    try:
        runner = Followup(args.cap, args.pilot, args.in_flight)
    except RuntimeError as reason:
        print(f"cannot start: {reason}")
        return EXIT_REFUSED
    planned = {v.name: runner.planned_calls(v) for v in VARIANTS}
    print(json.dumps({"planned_calls": planned}, indent=1))
    if not runner.ready(runner.q2):
        print("no in-quote items: run `python -m p11.followup prepare` first")
        return EXIT_REFUSED
    path = p11_state() / FILE_PROJECTION
    if args.plan_only:
        return 0
    if not args.pilot:
        projected = json.loads(path.read_text()) if path.exists() else {}
        if not projected.get("fits"):
            print("refused: no pilot projection yet, or it did not fit the cap")
            return EXIT_REFUSED
    if not runner.client.reachable():
        print(f"the gateway is not reachable at {budget.GATEWAY_URL}: the operator starts it with "
              f"scripts/start_gateway.sh --followup")
        return EXIT_REFUSED
    since = len(runner.ledger.events(run=metered.RUN, kind=ev.KIND_P11_CALL))
    stopped = runner.go()
    print(f"spent ${budget.spend().total():.2f} of ${args.cap:.2f}" + (f"; {stopped}" if stopped else "; complete"))
    if args.pilot:
        projected = projection(runner, since)
        path.write_text(json.dumps(projected, indent=1))
        print(json.dumps(projected, indent=1))
        print("the projection fits the cap: carry on" if projected["fits"] else "the projection is over the cap: stop")
    return 1 if stopped else 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="step", required=True)
    sub.add_parser("prepare")
    metered_step = sub.add_parser("run")
    metered_step.add_argument("--cap", type=float, required=True)
    metered_step.add_argument("--pilot", action="store_true")
    metered_step.add_argument("--plan-only", action="store_true")
    metered_step.add_argument("--in-flight", type=int, default=0, choices=range(0, budget.MAX_IN_FLIGHT + 1),
                              help="calls in flight (fewer leave a smaller soft-stop margin under the cap)")
    sub.add_parser("report")
    args = parser.parse_args(argv)
    if args.step == "prepare":
        return prepare()
    if args.step == "report":
        return write_report()
    return run_metered(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
