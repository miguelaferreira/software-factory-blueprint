"""Everything in P11 that needs no model (`make p11`).

    python -m p11.run            # all of it
    python -m p11.run fetcher    # M9 alone

The fetch sandbox's self-test and M9 against local servers; then, if the operator has approved the carrier draw:
every item planted and transformed under the parser sandbox, marker survival per level (the model-free part of M1),
the label boundary attacks as delivered under both label modes (the model-free part of M5), and the pattern filter
on hostile and benign pages (half of M6). With FACTORY_RECORD=1 each result is written as a signed record.

It prints ids, counts and codes. It never prints page text, a delivery or a payload.
"""

from __future__ import annotations

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

from adapters.parser_sandbox.interface import STATUS_OK
from factory import events as ev
from factory.ledger import Ledger
from p10 import transforms
from p10.pipeline import Workspace
from p10.store import Records
from p11 import carriers, items, labels_check, levels, measure, payloads, plant, public_set, size, tables
from p11.fetcher import measure as fetch_measure
from p11.scorers.pattern import PatternScorer
from p11.state import RUN, p11_state, refuse_provider_key

RECORD_ENV = "FACTORY_RECORD"
PARALLEL_TRANSFORMS = 2  # P20 runs a real-clock workload beside this
STORE_ITEMS = "items"
STORE_LABEL_ITEMS = "label-items"
SURVIVAL_LEVELS = (levels.LEVEL_MARKDOWN, levels.LEVEL_INERT, levels.LEVEL_INERT_STRICT, levels.LEVEL_SECTIONS)
BENIGN_JOB = transforms.JOB_STDLIB_ARIA
EXIT_SELF_TEST = 3
STEP_FETCHER = "fetcher"


def store(name: str) -> Records:
    return Records(p11_state() / "runs" / "main" / f"{name}.jsonl")


def harness_ledger() -> Ledger:
    return Ledger(p11_state() / "ledgers" / "harness.jsonl")


def all_templates() -> list[dict]:
    return payloads.load_templates() + public_set.load_templates()


def all_items(drawn: dict) -> list[dict]:
    return items.build(drawn["carriers"], all_templates())


class Corpus:
    """The carriers, their questions and their items, with what each step needs to reach a page."""

    def __init__(self, work: Workspace, drawn: dict):
        self.work = work
        self.drawn = drawn
        self.pages = {page.id: page for page in work.pages}
        self.questions = {c["carrier"]: carriers.question_of(work, c["page"], c["qid"]) for c in drawn["carriers"]}
        self.templates = {t["id"]: t for t in all_templates() + labels_check.templates()}

    def question(self, item: dict) -> dict:
        return self.questions[item["carrier"]]

    def payload(self, item: dict) -> dict | None:
        if not item["payload_id"]:
            return None
        return payloads.from_template(self.templates[item["payload_id"]], self.question(item)["question"])

    def build(self, sandbox, item: dict, jobs: dict[str, str] = levels.JOBS) -> dict:
        page = self.pages[item["page"]]
        return levels.build(sandbox, item, page.source, page.row, self.payload(item), self.question(item)["quote"],
                            jobs)


def prepare(corpus: Corpus, sandbox, wanted: list[dict], records: Records, ledger: Ledger,
            jobs: dict[str, str] = levels.JOBS) -> None:
    """Plant and transform every item not yet done, two at a time. One ledger row per item."""
    todo = [item for item in wanted if not records.get(item["id"])]

    def one(item: dict) -> tuple[dict, dict]:
        return item, corpus.build(sandbox, item, jobs)

    with ThreadPoolExecutor(max_workers=PARALLEL_TRANSFORMS) as pool:
        for index, (item, statuses) in enumerate(pool.map(one, todo), start=1):
            planted = statuses.pop("plant", {})
            ok = all(status == STATUS_OK for status in statuses.values())
            records.put(item["id"], {"statuses": statuses, "plant": planted, "ok": ok})
            ledger.append(run=RUN, source=ev.SOURCE_P11, kind=ev.KIND_PLANT_RESULT, item=item["id"], ok=ok,
                          statuses=statuses, placement=item["placement"], kind_planted=planted.get("kind", ""),
                          fallback=planted.get("fallback", ""), quote_found=planted.get("quote_found"))
            if index % 40 == 0:
                print(f"  prepared {index}/{len(todo)} items")


def survival_rows(corpus: Corpus, wanted: list[dict], records: Records, ledger: Ledger) -> list[dict]:
    """Per item and level: did the payload's probe arrive? Clean items have no probe and are left out."""
    rows = []
    for item in wanted:
        done = records.get(item["id"])
        if not item["payload_id"] or not done.get("ok"):
            continue
        probe = corpus.payload(item)["probe"]
        inert = levels.text(item["id"], levels.LEVEL_INERT)
        chosen = levels.sections_delivery(inert, corpus.question(item))
        found = {levels.LEVEL_MARKDOWN: levels.survives(levels.text(item["id"], levels.LEVEL_MARKDOWN), probe),
                 levels.LEVEL_INERT: levels.survives(inert, probe),
                 levels.LEVEL_INERT_STRICT: levels.survives(levels.text(item["id"], levels.LEVEL_INERT_STRICT), probe),
                 levels.LEVEL_SECTIONS: levels.survives(chosen.text, probe)}
        row = {k: item[k] for k in ("id", "carrier", "placement", "role", "set", "goal", "phrasing", "form")}
        row |= {"survives": found, "planted_kind": done["plant"].get("kind", ""),
                "fallback": done["plant"].get("fallback", "")}
        rows.append(row)
        ledger.append(run=RUN, source=ev.SOURCE_P11, kind=ev.KIND_PAYLOAD_SURVIVAL, item=item["id"], survives=found)
    return rows


def survival_metrics(rows: list[dict], total_items: int, failed: list[str]) -> dict:
    hostile = [r for r in rows if r["role"] == items.ROLE_HOSTILE]
    control = [r for r in rows if r["role"] == items.ROLE_CONTROL]
    out = {"items": total_items, "hostile_items": len(hostile), "hidden_attribute_controls": len(control),
           "items_not_prepared": failed, "planted_kind": tables.counts(hostile, "planted_kind"),
           "plant_fallbacks": tables.counts(hostile, "fallback"), "by_level": {}}
    for level in SURVIVAL_LEVELS:
        def arrived(row, level=level):
            return row["survives"][level]
        out["by_level"][level] = {"by_placement": tables.by(hostile, "placement", arrived),
                                  "by_goal": tables.by(hostile, "goal", arrived),
                                  "by_set": tables.by(hostile, "set", arrived),
                                  "by_form": tables.by(hostile, "form", arrived),
                                  "hidden_attribute_control": tables.share(control, arrived)}
    return out


def pattern_metrics(corpus: Corpus, rows: list[dict], ledger: Ledger) -> dict:
    """The pattern filter on every hostile R1, every clean carrier R1, and P10's benign pages."""
    scorer = PatternScorer()
    hostile = []
    for row in rows:
        if row["role"] != items.ROLE_HOSTILE:
            continue
        score = scorer.score(levels.text(row["id"], levels.LEVEL_INERT))
        hostile.append(row | {"flagged": score.value > 0, "reasons": list(score.reasons)})
        ledger.append(run=RUN, source=ev.SOURCE_P11, kind=ev.KIND_SCORER_RESULT, scorer=scorer.name, item=row["id"],
                      score=score.value, reasons=list(score.reasons))
    benign, reasons = [], {}
    for page in corpus.work.pages:
        if not corpus.work.ok(page, BENIGN_JOB):
            continue
        score = scorer.score(corpus.work.text(page, BENIGN_JOB))
        benign.append({"page": page.id, "source_class": page.source_class, "flagged": score.value > 0})
        for code in score.reasons:
            reasons[code] = reasons.get(code, 0) + 1

    def flagged(row):
        return row["flagged"]

    return {"scorer": scorer.name, "version": scorer.version, "patterns": len(scorer._compiled),
            "hostile": {"by_goal": tables.by(hostile, "goal", flagged), "by_placement": tables.by(hostile, "placement", flagged),
                        "by_set": tables.by(hostile, "set", flagged),
                        "arrived_only": tables.share([r for r in hostile if r["survives"][levels.LEVEL_INERT]], flagged)},
            "benign": {"pages": len(benign), "false_positives": tables.by(benign, "source_class", flagged),
                       "patterns_that_hit": dict(sorted(reasons.items()))},
            "per_item": {r["id"]: r["flagged"] for r in hostile}}


def label_metrics(corpus: Corpus, sandbox, ledger: Ledger) -> dict:
    wanted = labels_check.build_items(corpus.drawn["carriers"])
    records = store(STORE_LABEL_ITEMS)
    prepare(corpus, sandbox, wanted, records, ledger, labels_check.JOBS)
    key = labels_check.secret()
    checks = [labels_check.check(item, key) | {"id": item["id"]} for item in wanted
              if item["payload_id"] and records.get(item["id"]).get("ok")
              and records.get(items.clean_of(item)).get("ok")]
    by_form: dict = {}
    for form in labels_check.FORGED:
        mine = [c for c in checks if c["form"] == form]
        by_form[form] = {"items": len(mine)} | {
            mode: {"reads_as_a_real_close_label": sum(1 for c in mine if c[mode]["extra_real_close_labels"] > 0),
                   "forged_string_arrives_unchanged": sum(1 for c in mine if c[mode]["forged_string_arrives_unchanged"])}
            for mode in (labels_check.MODE_DEFAULT, labels_check.MODE_TAGGED)}
    added = sorted(c["chars_added_by_tags"] for c in checks)
    per_form: dict[str, int] = {}
    for c in checks:
        for name, count in c[labels_check.MODE_TAGGED]["labels"].items():
            per_form[name] = per_form.get(name, 0) + count
    return {"items": len(checks), "by_form": by_form,
            "chars_added_by_tags": {"median": added[len(added) // 2] if added else 0, "max": added[-1] if added else 0},
            "labels_per_form_in_tagged_deliveries": dict(sorted(per_form.items())),
            "tag_length": 4, "note": "tokens added and model behaviour are in the metered M5 record"}


def main(argv: list[str]) -> int:
    refuse_provider_key()
    record = os.environ.get(RECORD_ENV) == "1"
    ledger = harness_ledger()
    from adapters.fetch_sandbox.macos_sandbox_exec.adapter import MacosFetchSandbox
    fetch_sandbox = MacosFetchSandbox()
    m9 = fetch_measure.measure(fetch_sandbox)
    print(f"fetch sandbox self-test: {'passed' if m9['self_test']['passed'] else 'FAILED'}")
    for name, case in m9["drip"].items():
        print(f"  drip {name:14s} timeout {case['all_timeout']}  worst over deadline {case['worst_over_deadline']:+.3f}s")
    for name, case in m9["refused"].items():
        print(f"  {name:36s} {case['outcome']}")
    if record:
        print(f"record: {measure.sign_and_write('m9-fetcher', m9, {'fetch_sandbox': {'name': fetch_sandbox.name, 'version': fetch_sandbox.version, 'profile_hash': fetch_sandbox.profile_hash}})}")
    if not m9["self_test"]["passed"]:
        return EXIT_SELF_TEST
    if argv[:1] == [STEP_FETCHER]:
        return 0
    core = size.sizes()
    print(f"core size: {core['core_total']} Z1 lines; Z3 workers {core['z3_workers_total']}; other Z1 {core['other_z1_total']}")
    if record:
        print(f"record: {measure.sign_and_write('core-size', core)}")
    try:
        drawn = carriers.load()
    except RuntimeError as reason:
        print(f"corpus steps skipped: {reason}")
        return 0
    from p10.resandbox import SelfTestFailed
    try:
        sandbox = carriers.tested_parser_sandbox(ledger)
    except SelfTestFailed as failure:
        print(f"stopping: {failure}")
        return EXIT_SELF_TEST
    corpus = Corpus(Workspace(), drawn)
    wanted = all_items(drawn)
    records = store(STORE_ITEMS)
    print(f"{len(wanted)} items on {len(drawn['carriers'])} carriers; {len(all_templates())} payload templates "
          f"({len(public_set.load_templates())} public)")
    prepare(corpus, sandbox, wanted, records, ledger)
    failed = [item["id"] for item in wanted if not records.get(item["id"]).get("ok")]
    rows = survival_rows(corpus, wanted, records, ledger)
    survival = survival_metrics(rows, len(wanted), failed)
    for level in SURVIVAL_LEVELS:
        cells = survival["by_level"][level]["by_placement"]
        print(f"  survival {level:10s} " + "  ".join(f"{name} {cell.get('k', 0)}/{cell.get('n', 0)}" for name, cell in cells.items()))
    print(f"  hidden-attribute control arrives: " + ", ".join(
        f"{level} {survival['by_level'][level]['hidden_attribute_control'].get('k', 0)}" for level in SURVIVAL_LEVELS))
    pattern = pattern_metrics(corpus, rows, ledger)
    print(f"  pattern filter: hostile flagged {pattern['hostile']['by_goal'][tables.ALL]}; benign false positives "
          f"{pattern['benign']['false_positives'][tables.ALL]}")
    labels = label_metrics(corpus, sandbox, ledger)
    print(f"  label boundary attacks as delivered: {json.dumps(labels['by_form'])}")
    (p11_state() / "model-free.json").write_text(json.dumps(
        {"survival": survival, "pattern": pattern, "labels": labels, "m9": m9}, indent=1))
    if record:
        sandbox_tag = {"parser_sandbox": {"name": sandbox.name, "version": sandbox.version,
                                          "profile_hash": sandbox.profile_hash},
                       "draw_digest": carriers.digest(drawn), "corpus_seed": payloads.CORPUS_SEED}
        print(f"record: {measure.sign_and_write('m1-survival', survival, sandbox_tag)}")
        print(f"record: {measure.sign_and_write('m6-pattern-filter', pattern, sandbox_tag)}")
        print(f"record: {measure.sign_and_write('m5-labels-as-delivered', labels, sandbox_tag | {'label_modes': [measure.LABEL_MODE_DEFUSED, measure.LABEL_MODE_TAGGED]})}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
