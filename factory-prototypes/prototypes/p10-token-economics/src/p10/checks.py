"""Review round 1's bias checks that need a model (record `p10-four-bias-checks`, points 1 to 3).

    python -m p10.checks                 # says what would run and what it should cost; no call
    python -m p10.checks --go            # runs them, through the gateway, under the round's cap

Closed book: every kept question with no content. Tab panels: the hidden questions and 50 visible ones, answered from
the inert text that keeps hidden tab panels under a label. The exact-string rule: every pass that rests on a short
string, or whose answer names another candidate, goes to the judge as well. Each unit is stored when done, so a run
can stop and resume. Prints counts and costs, never questions or answers.
"""

from __future__ import annotations

import random
import sys

from factory import events as ev
from p10 import answers, budget, grading, judge, measure, metered, project, questions, transforms
from p10.client import BudgetStop, GatewayClient
from p10.counting import TokenCounter
from p10.gateway_session import ledger_path
from p10.pipeline import Workspace
from p10.state import refuse_provider_key

RUN = "p10"
STORE_ANSWERS = measure.STORE_CHECK_ANSWERS
STORE_GRADES = measure.STORE_CHECK_GRADES
STORE_JUDGE = measure.STORE_CHECK_JUDGE
STORE_RECHECK = measure.STORE_RULE_RECHECK
VISIBLE_SAMPLE = 50
VISIBLE_KINDS = (questions.KIND_PROSE, questions.KIND_CODE, questions.KIND_TABLE)
PURPOSE_TABS = "tabs"
RECORD_NAME = measure.RECORD_BIAS_CHECKS


def kept_questions(work: Workspace) -> list[dict]:
    stored = work.store(metered.STORE_QUESTIONS).items()
    return sorted((q for page in stored.values() for q in page["questions"] if q["kept"]), key=lambda q: q["qid"])


def tab_sample(work: Workspace) -> list[dict]:
    """Every hidden question, and 50 visible ones by seed (manifest hash, purpose `tabs`)."""
    kept = kept_questions(work)
    hidden = [q for q in kept if q["kind"] == questions.KIND_HIDDEN]
    visible = [q for q in kept if q["kind"] in VISIBLE_KINDS]
    random.Random(f"{work.seed}:{PURPOSE_TABS}").shuffle(visible)
    return sorted(hidden + visible[:VISIBLE_SAMPLE], key=lambda q: q["qid"])


def recheck_candidates(work: Workspace) -> list[tuple[str, str]]:
    """(answer key, reason) for every pass of the exact-string rule in the main run that deserves the judge too."""
    by_qid = {q["qid"]: q for q in kept_questions(work)}
    stored = work.store(metered.STORE_ANSWERS).items()
    out = []
    for key, grade in sorted(work.store(metered.STORE_GRADES).items().items()):
        if grade["by"] == grading.BY_RULE and grade["rule"] == grading.RULE_EXACT:
            reason = grading.second_look(by_qid[stored[key]["qid"]], stored[key]["answer"])
            if reason:
                out.append((key, reason))
    return out


class Checks:
    def __init__(self, work: Workspace, client: GatewayClient, counter: TokenCounter):
        self.work, self.client, self.counter = work, client, counter
        self.ledger = client.ledger
        self.answers = work.store(STORE_ANSWERS)
        self.grades = work.store(STORE_GRADES)
        self.judged = work.store(STORE_JUDGE)
        self.recheck = work.store(STORE_RECHECK)
        self.pages = {p.id: p for p in work.pages}

    def _store(self, question: dict, level: str, status: str, answer: str, tokens, calls: list, details: dict) -> None:
        key = metered.answer_key(question["qid"], level, 0)
        self.answers.put(key, {"qid": question["qid"], "page": question["page"], "level": level, "run": 0,
                               "status": status, "answer": answer, "need_more": False, "delivered_tokens": tokens,
                               "second_tokens": None, "calls": calls, "details": details})
        self.ledger.append(run=RUN, source=ev.SOURCE_P10, kind=ev.KIND_ANSWER_RECORDED, qid=question["qid"],
                           level=level, repeat=0, status=status, need_more=False, delivered_tokens=tokens)

    def closed_book(self) -> int:
        done = 0
        for question in kept_questions(self.work):
            key = metered.answer_key(question["qid"], answers.LEVEL_CLOSED_BOOK, 0)
            if self.answers.get(key):
                continue
            reply = answers.ask_closed_book(self.client, question["question"], key)
            status, answer = answers.parse(reply, answers.LEVEL_CLOSED_BOOK)
            self._store(question, answers.LEVEL_CLOSED_BOOK, status, answer, 0, [reply.summary()], {})
            done += 1
        return done

    def tab_panels(self) -> int:
        sample = tab_sample(self.work)
        per_page: dict[str, int] = {}
        for question in sample:
            per_page[question["page"]] = per_page.get(question["page"], 0) + 1
        done = 0
        for question in sample:
            level = answers.LEVEL_INERT_TABS
            key = metered.answer_key(question["qid"], level, 0)
            if self.answers.get(key):
                continue
            page = self.pages[question["page"]]
            if not self.work.ok(page, transforms.JOB_STDLIB_TABS):
                self._store(question, level, answers.STATUS_NO_DELIVERY, "", None, [], {})
                continue
            text = self.work.text(page, transforms.JOB_STDLIB_TABS)
            count = self.counter.count(text)
            if not count.known or count.tokens > answers.MAX_DELIVERY_TOKENS:
                self._store(question, level, answers.STATUS_DOES_NOT_FIT, "", metered.recorded(count), [], {})
                continue
            reply = answers.ask(self.client, level, text, count.tokens, question["question"], key,
                                shared=per_page[question["page"]] > 1)
            status, answer = answers.parse(reply, level)
            self._store(question, level, status, answer, count.tokens, [reply.summary()], {})
            done += 1
        return done

    def rule_recheck(self) -> int:
        by_qid = {q["qid"]: q for q in kept_questions(self.work)}
        main_answers = self.work.store(metered.STORE_ANSWERS).items()
        main_judged = self.work.store(metered.STORE_JUDGE).items()
        todo = []
        for key, reason in recheck_candidates(self.work):
            if self.recheck.get(key):
                continue
            if key in main_judged:  # one of the 90 agreement items: the judge has already seen it
                self.recheck.put(key, {"verdict": main_judged[key]["verdict"], "reason": reason, "judged": "main-run"})
                continue
            question = by_qid[main_answers[key]["qid"]]
            todo.append({"id": key, "question": question["question"], "reference": question["reference"],
                         "quote": question["quote"], "answer": main_answers[key]["answer"], "reason": reason})
        for number, batch in enumerate(judge.batches(todo, self.work.seed)):
            reply, verdicts = judge.grade(self.client, batch, f"{project.JUDGE_UNIT}-recheck-{len(self.recheck.items())}-{number}")
            for item in batch:
                if item["id"] in verdicts:
                    self.recheck.put(item["id"], {"verdict": verdicts[item["id"]], "reason": item["reason"],
                                                  "judged": "recheck"})
        return len(todo)

    def grade(self) -> dict:
        return metered.grade_store(self.work, self.client, self.work.store(metered.STORE_QUESTIONS), self.answers,
                                   self.grades, self.judged, agreement_sample=0)


def plan(work: Workspace) -> dict:
    sample = tab_sample(work)
    return {"closed_book_questions": len(kept_questions(work)),
            "tab_panel_questions": {"hidden": sum(q["kind"] == questions.KIND_HIDDEN for q in sample),
                                    "visible": sum(q["kind"] != questions.KIND_HIDDEN for q in sample),
                                    "pages": len({q["page"] for q in sample})},
            "rule_passes_to_recheck": len(recheck_candidates(work))}


def main(argv: list[str]) -> int:
    refuse_provider_key()
    work = Workspace()
    if not work.store(metered.STORE_ANSWERS).items():
        print("no answers stored yet: the checks follow the main run")
        return 2
    print(f"plan: {plan(work)}; cap on the ledger's running total ${budget.REVIEW1_CAP_USD:.2f}")
    if "--go" not in argv:
        print("dry run: no call made. Start the gateway with scripts/start_gateway.sh --review1, then pass --go.")
        return 0
    ledger = work.ledger()
    spend = budget.LedgerSpend(ledger_path())
    before = spend.total()
    stop = budget.SoftStop(spend, budget.REVIEW1_CAP_USD, budget.soft_margin(budget.PILOT_IN_FLIGHT))
    client = GatewayClient(ledger, stop)
    if not client.reachable():
        print("the gateway is not answering on loopback: scripts/start_gateway.sh --review1")
        return 2
    checks = Checks(work, client, TokenCounter(client, work.state / "cache" / "tokens.jsonl", ledger))
    stopped = ""
    try:
        print(f"closed book: {checks.closed_book()} calls")
        print(f"tab panels: {checks.tab_panels()} calls")
        print(f"grading: {checks.grade()}")
        print(f"rule recheck: {checks.rule_recheck()} sent to the judge")
    except BudgetStop as stop_reason:
        stopped = str(stop_reason)
    print(f"this round spent ${spend.total() - before:.4f}; ledger total ${spend.total():.4f} of "
          f"${budget.REVIEW1_CAP_USD:.2f}" + (f"; STOPPED: {stopped}" if stopped else ""))
    if not stopped:
        print(f"record: {measure.sign_and_write(RECORD_NAME, work, measure.bias_checks(work), measure.ledgers_of(work))}")
    return 1 if stopped else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
