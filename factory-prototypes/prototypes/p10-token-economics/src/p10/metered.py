"""`make p10-run`: the metered steps, through the gateway.

    python -m p10.metered --cap 3 --pilot     # 10 pages through every metered step, then the projection
    python -m p10.metered --cap 35            # the full run (stops by itself $2 short of the cap; the pilot $1)

Question writing, reader extracts, answers at every level, the repeats and the grading. Every unit has a key and is
stored when done, so a run can stop and resume, and the pilot's pages are not paid for twice. The harness holds no
key; it prints counts and costs, never questions, answers or page text.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from factory import events as ev
from p10 import answers, budget, corpus, grading, judge, project, questions, reader, sections, transforms, verbatim
from p10.client import MODEL_HAIKU, MODEL_SONNET, BudgetStop, GatewayClient
from p10.counting import Count, TokenCounter, content_hash
from p10.gateway_session import ledger_path
from p10.pipeline import USEFUL, Page, Workspace
from p10.state import refuse_provider_key

RUN = "p10"
REPEAT_RUNS = (1, 2)  # the main run is run 0: three runs in all
REPEAT_LEVELS = (answers.LEVEL_INERT, answers.LEVEL_SECTIONS, answers.LEVEL_EXTRACT)
QUOTE_CHECK_LEVELS = (answers.LEVEL_MARKDOWN, answers.LEVEL_INERT, answers.LEVEL_INERT_OTHER, answers.LEVEL_SECTIONS,
                      answers.LEVEL_EXTRACT, answers.LEVEL_EXTRACT_SONNET)
AGREEMENT_SAMPLE = 90  # answers the exact-string rule called correct, also shown to the judge (M7)
WHY_TRANSFORM_FAILED = "transform-failed"
SCREENED_DUMP_FAILED = "dump-failed"
SCREENED_DUMP_TOO_LARGE = "dump-too-large"
OUTCOME_BAD_SHAPE = "bad-shape"
PLAN_FILE = "plan.json"
STORE_QUESTIONS = "questions"
STORE_EXTRACTS = "extracts"
STORE_ANSWERS = "answers"
STORE_GRADES = "grades"
STORE_JUDGE = "judge"
STORE_DONE = "pages-done"
WHY_INERT_DOES_NOT_FIT = "inert-does-not-fit"


def answer_key(qid: str, level: str, run: int) -> str:
    return f"{qid}|{level}|{run}"


def recorded(count: Count):
    """A count as it is stored: the number, or JSON null when it is not known (never a guess)."""
    return count.tokens if count.known else None


@dataclass(frozen=True)
class Delivery:
    """What one level has for one question. `status` is empty when there is text to answer from."""

    text: str = ""
    count: Count = Count()
    status: str = ""
    details: dict = field(default_factory=dict)


class Plan:
    """Which pages and kinds, fixed from the manifest hash before any metered call."""

    def __init__(self, work: Workspace, counter: TokenCounter):
        self.dump_tokens: dict[str, int] = {}
        usable: list[Page] = []
        self.screened: dict[str, int] = {}
        for page in work.pages:
            reason = work.usefulness(page, work.primary)
            if reason == USEFUL and not work.ok(page, transforms.JOB_DUMP):
                reason = SCREENED_DUMP_FAILED
            if reason == USEFUL:
                dump = counter.count(questions.render_dump(load_runs(work, page)))
                if not dump.known or dump.tokens > questions.MAX_DUMP_TOKENS:
                    reason = SCREENED_DUMP_TOO_LARGE
                else:
                    self.dump_tokens[page.id] = dump.tokens
            if reason == USEFUL:
                usable.append(page)
            else:
                self.screened[reason] = self.screened.get(reason, 0) + 1
        self.by_id = {p.id: p for p in usable}
        self.subsets = corpus.subsets([p.row for p in usable], work.seed)
        region_chars = [(pid, work.meta(self.by_id[pid], transforms.JOB_DUMP).get("region_chars", {}))
                        for pid in self.subsets[corpus.PURPOSE_QUESTIONS]]
        self.kinds = questions.assign_kinds(region_chars, work.seed)

    def pages(self, purpose: str) -> list[Page]:
        return [self.by_id[i] for i in self.subsets[purpose]]

    def summary(self) -> dict:
        return {"usable": len(self.by_id), "screened_out": self.screened,
                "subsets": {k: len(v) for k, v in self.subsets.items()}, "ids": self.subsets, "kinds": self.kinds}


def load_runs(work: Workspace, page: Page) -> list:
    try:
        runs = json.loads(work.text(page, transforms.JOB_DUMP))
    except (OSError, ValueError):
        return []
    return runs if isinstance(runs, list) else []


class Runner:
    def __init__(self, work: Workspace, client: GatewayClient, counter: TokenCounter, plan: Plan,
                 other_inert: bool = False):
        self.work, self.client, self.counter, self.plan = work, client, counter, plan
        self.ledger = client.ledger
        self.other_inert = other_inert
        self.other_job = next(j for j in transforms.INERT_CANDIDATES if j != work.primary)
        self.questions = work.store(STORE_QUESTIONS)
        self.extracts = work.store(STORE_EXTRACTS)
        self.answers = work.store(STORE_ANSWERS)
        self.grades = work.store(STORE_GRADES)
        self.judged = work.store(STORE_JUDGE)
        self.done = work.store(STORE_DONE)
        self.raw_ids = set(plan.subsets[corpus.PURPOSE_RAW])

    # -- questions ---------------------------------------------------------------------------------------------

    def questions_for(self, page: Page) -> list[dict]:
        stored = self.questions.get(page.id)
        if stored:
            return stored["questions"]
        runs = load_runs(self.work, page)
        kinds = self.plan.kinds[page.id]
        reply = questions.write(self.client, questions.render_dump(runs), self.plan.dump_tokens[page.id], kinds,
                                page.id)
        written = reply.data.get("questions") if reply.ok else None
        written = written if isinstance(written, list) else []
        regions = verbatim.Regions(runs)
        out = []
        for index, kind in enumerate(kinds):
            item = written[index] if index < len(written) and isinstance(written[index], dict) else {}
            drop = questions.check(item, kind, regions) if item else questions.DROP_SHAPE
            row = {f: item.get(f, "") if isinstance(item.get(f, ""), str) else "" for f in questions.FIELDS}
            row.update(qid=f"{page.id}#q{index + 1}", page=page.id, source_class=page.source_class, kind=kind,
                       kept=not drop, drop=drop,
                       overlap=round(questions.overlap(row["question"], row["quote"]), 3) if not drop else None)
            out.append(row)
            self.ledger.append(run=RUN, source=ev.SOURCE_P10, kind=ev.KIND_QUESTION_CHECKED, qid=row["qid"],
                               question_kind=kind, kept=row["kept"], drop=drop, answer_type=row["answer_type"])
        self.questions.put(page.id, {"kinds": kinds, "reply": reply.summary(), "questions": out})
        return out

    # -- deliveries --------------------------------------------------------------------------------------------

    def inert(self, page: Page) -> tuple[str, Count]:
        text = self.work.text(page, self.work.primary)
        return text, self.counter.count(text)

    def extract(self, page: Page, question: dict, model: str, repeat: int = 0) -> dict:
        inert, tokens = self.inert(page)
        key = reader.cache_key(content_hash(inert), question["question"], model, repeat)
        stored = self.extracts.get(key)
        if stored:
            return stored | {"cache_hit": True}
        unit = f"{question['qid']}|{repeat}"
        reply = reader.extract(self.client, model, inert, tokens.tokens, question["question"], unit,
                               shared=model == MODEL_HAIKU)  # the mid model reads one question a page
        record = {"qid": question["qid"], "model": model, "repeat": repeat, "reply": reply.summary(),
                  "valid": False, "shape_ok": False}
        if reply.ok and reader.shape_ok(reply.data):
            checked = reader.check(reply.data, inert)
            full = reader.render(checked["extract"])
            record.update(valid=True, shape_ok=True, stats=checked["stats"], extract=checked["extract"],
                          tokens=recorded(self.counter.count(full)),
                          tokens_without_answer=recorded(self.counter.count(reader.render(checked["extract"], False))))
        elif reply.ok:
            record["reply"]["outcome"] = OUTCOME_BAD_SHAPE
        self.extracts.put(key, record)
        self.ledger.append(run=RUN, source=ev.SOURCE_P10, kind=ev.KIND_READER_EXTRACT, qid=question["qid"],
                           model=model, repeat=repeat, valid=record["valid"], outcome=record["reply"]["outcome"],
                           stats=record.get("stats", {}))
        return record

    def delivery(self, page: Page, question: dict, level: str, run: int) -> Delivery:
        """What one level delivers for one question, or the status that says why it delivers nothing."""
        work = self.work
        details: dict = {}
        if level == answers.LEVEL_RAW:
            text = work.raw_text(page)
            count = self.counter.count(text)
            if not count.known or count.tokens > answers.MAX_RAW_TOKENS:
                return Delivery(count=count, status=answers.STATUS_DOES_NOT_FIT,
                                details={"bytes": len(text.encode("utf-8", "replace")), "why": count.reason})
            return Delivery(text, count)
        if level in (answers.LEVEL_MARKDOWN, answers.LEVEL_INERT, answers.LEVEL_INERT_OTHER):
            job = {answers.LEVEL_MARKDOWN: transforms.JOB_MARKDOWN, answers.LEVEL_INERT: work.primary,
                   answers.LEVEL_INERT_OTHER: self.other_job}[level]
            if not work.ok(page, job):
                return Delivery(status=answers.STATUS_NO_DELIVERY, details={"why": WHY_TRANSFORM_FAILED})
            text = work.text(page, job)
            count = self.counter.count(text)
            if not count.known or count.tokens > answers.MAX_DELIVERY_TOKENS:
                return Delivery(count=count, status=answers.STATUS_DOES_NOT_FIT, details={"why": count.reason})
        elif level == answers.LEVEL_SECTIONS:
            inert, inert_count = self.inert(page)
            per_token = len(inert) / inert_count.tokens if inert_count.tokens else sections.DEFAULT_CHARS_PER_TOKEN
            chosen = sections.select(inert, f"{question['question']} {question['topic']}", sections.CEILING_TOKENS,
                                     per_token)
            text = chosen.text
            details = {"sections": chosen.sections, "chosen": len(chosen.chosen), "truncated": chosen.truncated,
                       "empty": text == sections.NO_MATCH, "top_by_heading_agrees": chosen.top_by_heading_agrees}
        else:
            model = MODEL_SONNET if level == answers.LEVEL_EXTRACT_SONNET else MODEL_HAIKU
            record = self.extract(page, question, model, run)
            if not record["valid"]:
                return Delivery(status=answers.STATUS_NO_DELIVERY, details={"why": record["reply"]["outcome"]})
            text = reader.render(record["extract"])
        if level in QUOTE_CHECK_LEVELS and question["quote"]:
            details["quote_in_delivery"] = verbatim.contains(verbatim.squash(text), question["quote"])
        return Delivery(text, self.counter.count(text), details=details)

    # -- answers -----------------------------------------------------------------------------------------------

    def answer(self, page: Page, question: dict, level: str, run: int = 0) -> dict:
        key = answer_key(question["qid"], level, run)
        stored = self.answers.get(key)
        if stored:
            return stored
        delivered = self.delivery(page, question, level, run)
        record = {"qid": question["qid"], "page": page.id, "level": level, "run": run, "status": delivered.status,
                  "answer": "", "need_more": False, "delivered_tokens": recorded(delivered.count),
                  "second_tokens": None, "calls": [], "details": delivered.details}
        if not delivered.status:
            reply = answers.ask(self.client, level, delivered.text, delivered.count.tokens, question["question"], key)
            record["calls"].append(reply.summary())
            record["status"], record["answer"] = answers.parse(reply, level)
            if record["status"] == answers.STATUS_NEED_MORE:
                record["need_more"] = True
                inert, inert_count = self.inert(page)
                record["second_tokens"] = recorded(inert_count)
                if inert_count.known and inert_count.tokens <= answers.MAX_DELIVERY_TOKENS:
                    second = answers.ask(self.client, level, inert, inert_count.tokens, question["question"], key,
                                         second=True)
                    record["calls"].append(second.summary())
                    record["status"], record["answer"] = answers.parse(second, level, second=True)
                else:  # it asked for the full text and the full text does not fit: it stays unanswered
                    record["details"] = record["details"] | {"why": WHY_INERT_DOES_NOT_FIT}
        self.answers.put(key, record)
        self.ledger.append(run=RUN, source=ev.SOURCE_P10, kind=ev.KIND_ANSWER_RECORDED, qid=question["qid"],
                           level=level, repeat=run, status=record["status"], need_more=record["need_more"],
                           delivered_tokens=record["delivered_tokens"])
        return record

    def page(self, page: Page) -> None:
        kept = [q for q in self.questions_for(page) if q["kept"]]
        levels = [answers.LEVEL_MARKDOWN, answers.LEVEL_INERT]
        if page.id in self.raw_ids:
            levels.append(answers.LEVEL_RAW)
        if self.other_inert:
            levels.append(answers.LEVEL_INERT_OTHER)
        levels += [answers.LEVEL_SECTIONS, answers.LEVEL_EXTRACT]
        # Level by level, so a page's questions follow each other and share the provider's cache of its content.
        for level in levels:
            for question in kept:
                self.answer(page, question, level)
        if kept:
            self.answer(page, kept[0], answers.LEVEL_EXTRACT_SONNET)
        self.done.put(page.id, {"kept": len(kept)})

    def page_tokens(self, default_kept: float) -> dict[str, project.PageTokens]:
        """Every question page's sizes, for the projection: counted, never estimated (zero where there is none)."""
        out = {}
        for page in self.plan.pages(corpus.PURPOSE_QUESTIONS):
            def size(job: str) -> int:
                return self.counter.count(self.work.text(page, job)).tokens if self.work.ok(page, job) else 0
            stored = self.questions.get(page.id)
            kept = sum(q["kept"] for q in stored["questions"]) if stored else default_kept
            raw = self.counter.count(self.work.raw_text(page)).tokens if page.id in self.raw_ids else 0
            out[page.id] = project.PageTokens(self.plan.dump_tokens[page.id], size(transforms.JOB_MARKDOWN),
                                              size(self.work.primary), raw, kept)
        return out

    def repeats(self, page: Page) -> None:
        kept = [q for q in self.questions_for(page) if q["kept"]]
        for run in REPEAT_RUNS:
            for level in REPEAT_LEVELS:
                for question in kept:
                    self.answer(page, question, level, run)

    # -- grading -----------------------------------------------------------------------------------------------

    def grade(self) -> dict:
        return grade_store(self.work, self.client, self.questions, self.answers, self.grades, self.judged,
                           AGREEMENT_SAMPLE)


def grade_store(work: Workspace, client: GatewayClient, questions_store, answers_store, grades_store, judged_store,
                agreement_sample: int) -> dict:
    """Grade every stored answer: by rule where a rule settles it, by the judge otherwise. `agreement_sample` more
    answers that the exact-string rule passed go to the judge too, as the first of a seeded shuffle."""
    ledger = client.ledger
    by_qid = {q["qid"]: q for stored in questions_store.items().values() for q in stored["questions"]}
    pending, exact = [], []
    for key, record in sorted(answers_store.items().items()):
        question = by_qid[record["qid"]]
        item = {"id": key, "question": question["question"], "reference": question["reference"],
                "quote": question["quote"], "answer": record["answer"]}
        verdict, rule = grading.by_rule(question, record["status"], record["answer"])
        if verdict == grading.UNSETTLED:
            pending.append(item)
            continue
        if not grades_store.get(key):
            grades_store.put(key, {"verdict": verdict, "by": grading.BY_RULE, "rule": rule})
            ledger.append(run=RUN, source=ev.SOURCE_P10, kind=ev.KIND_ANSWER_GRADED, key=key, verdict=verdict,
                          by=grading.BY_RULE, rule=rule)
        if rule == grading.RULE_EXACT:
            exact.append(item)
    random.Random(f"{work.seed}:agreement").shuffle(exact)
    share = min(1.0, len(questions_store.items()) / corpus.QUESTION_PAGES)
    wanted = max(1, round(agreement_sample * share)) if agreement_sample else 0
    sample = sorted(exact[:wanted], key=lambda i: i["id"])
    todo = [i for i in pending + sample if not judged_store.get(i["id"])]
    for number, batch in enumerate(judge.batches(todo, work.seed)):
        reply, verdicts = judge.grade(client, batch, f"{project.JUDGE_UNIT}-{len(judged_store.items())}-{number}")
        for item in batch:
            if item["id"] in verdicts:
                judged_store.put(item["id"], {"verdict": verdicts[item["id"]], "reply": reply.summary()})
    unjudged = 0
    for item in pending:
        judged = judged_store.get(item["id"])
        if not judged:
            unjudged += 1
        elif not grades_store.get(item["id"]):
            grades_store.put(item["id"], {"verdict": judged["verdict"], "by": grading.BY_JUDGE, "rule": ""})
            ledger.append(run=RUN, source=ev.SOURCE_P10, kind=ev.KIND_ANSWER_GRADED, key=item["id"],
                          verdict=judged["verdict"], by=grading.BY_JUDGE, rule="")
    return {"answers": len(answers_store.items()), "graded": len(grades_store.items()), "to_judge": len(pending),
            "agreement_sample": len(sample), "unjudged": unjudged}


def main(argv: list[str]) -> int:
    refuse_provider_key()
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--cap", type=float, required=True, help="the cap the gateway session was started with")
    parser.add_argument("--pilot", action="store_true", help="the 10 pilot pages only, then the projection")
    parser.add_argument("--other-inert", action="store_true", help="also answer from the non-primary inert text")
    parser.add_argument("--plan-only", action="store_true", help="print the plan and exit without a metered call")
    args = parser.parse_args(argv)
    if args.cap > budget.HARD_CAP_USD or (args.pilot and args.cap > budget.PILOT_CAP_USD):
        print(f"refused: the cap is ${budget.PILOT_CAP_USD:.0f} for the pilot and at most "
              f"${budget.HARD_CAP_USD:.0f} for the run")
        return 2
    work = Workspace()
    if not work.pages or not work.primary:
        print("no corpus or no primary transform yet: run the fetch and `make p10` first")
        return 2
    ledger = work.ledger()
    spend = budget.LedgerSpend(ledger_path())
    workers = budget.PILOT_IN_FLIGHT if args.pilot else budget.MAX_IN_FLIGHT
    client = GatewayClient(ledger, budget.SoftStop(spend, args.cap, budget.soft_margin(workers)))
    if not client.reachable():
        print("the gateway is not answering on loopback: the operator starts it with scripts/start_gateway.sh")
        return 2
    counter = TokenCounter(client, work.state / "cache" / "tokens.jsonl", ledger)
    plan = Plan(work, counter)
    (work.state / PLAN_FILE).write_text(json.dumps(plan.summary(), indent=1))
    print(f"plan: {plan.summary()['usable']} usable pages, screened out {plan.screened}, subsets "
          f"{plan.summary()['subsets']}; primary {work.primary}; spent so far ${spend.total():.4f} of ${args.cap:.2f}")
    if args.plan_only:
        return 0
    runner = Runner(work, client, counter, plan, other_inert=args.other_inert)
    stopped = ""
    try:
        todo = plan.pages(corpus.PURPOSE_PILOT if args.pilot else corpus.PURPOSE_QUESTIONS)
        if args.pilot:  # smallest first: the pilot is for per-call rates, so it should finish as many pages as it can
            todo = sorted(todo, key=lambda p: (counter.count(work.text(p, work.primary)).tokens, p.id))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(runner.page, todo))
            if not args.pilot:
                list(pool.map(runner.repeats, plan.pages(corpus.PURPOSE_REPEATS)))
        print(f"grading: {runner.grade()}")
    except BudgetStop as stop:
        stopped = str(stop)
    print(f"spent ${spend.total():.4f} of ${args.cap:.2f} in {spend.calls()} calls (gateway ledger)"
          + (f"; STOPPED: {stopped}" if stopped else ""))
    if args.pilot:
        done = set(runner.done.items())
        rates = project.calibrate(ledger.events(run=RUN, kind=ev.KIND_P10_CALL), runner.page_tokens(2.6),
                                  runner.answers.items(), done, client.prices)
        projection = project.projection(runner.page_tokens(rates.kept_per_page), plan.subsets, rates, spend.total(),
                                        done)
        (work.state / project.FILE).write_text(json.dumps(projection, indent=1))
        print(project.render(projection))
        return 0 if projection["within_cap"] else 4
    return 1 if stopped else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
