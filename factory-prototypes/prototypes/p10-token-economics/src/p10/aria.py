"""Review round 2's check of the `aria-hidden` rule, the part that needs a model (record
`p10-the-aria-hidden-check`, points 5 and 6).

    python -m p10.aria                 # the plan and its price; no call
    python -m p10.aria --go            # runs it, through the gateway, under the round's cap

The hidden questions whose quote only `aria-hidden` hides, and 50 visible ones by seed, answered from the inert text
that keeps such text under a label. Where that text is byte for byte the primary's, the primary's answer and grade are
taken and no call is made. The plan is priced before the first call, and visible questions are dropped from the end
of the seeded order until it fits the cap. Prints counts and costs, never questions or answers.
"""

from __future__ import annotations

import hashlib
import random
import sys
from dataclasses import dataclass, field

from factory import events as ev
from p10 import answers, budget, checks, client as gateway, grading, measure, metered, questions, transforms
from p10.client import BudgetStop, GatewayClient
from p10.counting import TokenCounter
from p10.gateway_session import ledger_path
from p10.pipeline import Workspace
from p10.state import refuse_provider_key

RUN = "p10"
LEVEL = answers.LEVEL_INERT_ARIA
JOB = transforms.JOB_STDLIB_ARIA
PURPOSE = "aria"
VISIBLE_SAMPLE = 50
JUDGE_ALLOWANCE_USD = 0.10
IN_FLIGHT = 1
RULE_PREFIX = "hidden:aria-hidden"  # as the dump that names rules writes it, with or without `+tabpanel`
RECORD_NAME = measure.RECORD_ARIA
HOW_NEW = "new-call"
HOW_CARRIED = "carried-from-R1"  # the delivery is the same bytes, so the primary's answer stands
HOW_NO_DELIVERY = "no-delivery"
KEY_CARRIED = measure.KEY_CARRIED


@dataclass(frozen=True)
class Planned:
    question: dict
    how: str
    tokens: int = 0  # the delivery's size, for a new call
    counted: bool = True  # False when the gateway was down and the size is characters over four
    expected_usd: float = 0.0
    worst_usd: float = 0.0


@dataclass
class Plan:
    hidden: list[Planned] = field(default_factory=list)
    visible: list[Planned] = field(default_factory=list)  # a prefix of the seeded order
    dropped: int = 0  # visible questions left out to fit the cap
    room_usd: float = 0.0  # the cap less what the ledger already holds

    @property
    def items(self) -> list[Planned]:
        return self.hidden + self.visible

    @property
    def new_calls(self) -> list[Planned]:
        return [item for item in self.items if item.how == HOW_NEW]

    @property
    def expected_usd(self) -> float:
        return sum(item.expected_usd for item in self.new_calls) + (JUDGE_ALLOWANCE_USD if self.new_calls else 0.0)

    @property
    def margin_usd(self) -> float:
        return max((item.worst_usd for item in self.new_calls), default=0.0)

    @property
    def fits(self) -> bool:
        return self.expected_usd <= self.room_usd - self.margin_usd

    def counts(self) -> dict:
        def split(items: list[Planned]) -> dict:
            return {how: sum(1 for item in items if item.how == how) for how in (HOW_NEW, HOW_CARRIED, HOW_NO_DELIVERY)}

        return {"hidden_under_aria_hidden": split(self.hidden), "visible": split(self.visible),
                "visible_dropped_to_fit": self.dropped, "pages_with_a_new_call": len({i.question["page"]
                                                                                    for i in self.new_calls}),
                "sizes_counted": all(item.counted for item in self.new_calls),
                "expected_usd": round(self.expected_usd, 4), "margin_usd": round(self.margin_usd, 4),
                "room_usd": round(self.room_usd, 4), "fits": self.fits}


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def hidden_under_aria(work: Workspace) -> list[dict]:
    """The kept hidden questions whose quote `aria-hidden` hides."""
    pages = {p.id: p for p in work.pages}
    return [q for q in checks.kept_questions(work) if q["kind"] == questions.KIND_HIDDEN
            and measure.hiding_rule(work, pages[q["page"]], q).startswith(RULE_PREFIX)]


def visible_order(work: Workspace) -> list[dict]:
    """Every kept visible question in the seeded order (manifest hash, purpose `aria`); the sample is a prefix."""
    visible = [q for q in checks.kept_questions(work) if q["kind"] in checks.VISIBLE_KINDS]
    random.Random(f"{work.seed}:{PURPOSE}").shuffle(visible)
    return visible


def mean_output_usd(work: Workspace, prices) -> float:
    """What the output of one R1 answer cost in the run, on average."""
    rate = prices.models[answers.MODEL]["output"] / 1_000_000
    costs = [call["usage"].get("output_tokens", 0) * rate for record in work.store(metered.STORE_ANSWERS).items().values()
             if record["level"] == answers.LEVEL_INERT and record["run"] == 0 for call in record["calls"][:1]]
    return sum(costs) / len(costs) if costs else 0.0


def make_plan(work: Workspace, counter: TokenCounter, prices, room_usd: float) -> Plan:
    pages = {p.id: p for p in work.pages}
    output_usd = mean_output_usd(work, prices)
    write_rate = prices.models[answers.MODEL]["cache_write"] / 1_000_000

    def planned(question: dict) -> Planned:
        page = pages[question["page"]]
        if not work.ok(page, JOB) or not work.ok(page, work.primary):
            return Planned(question, HOW_NO_DELIVERY)
        text = work.text(page, JOB)
        if _digest(text) == _digest(work.text(page, work.primary)):
            return Planned(question, HOW_CARRIED)
        count = counter.count(text)
        tokens = count.tokens if count.known else counter.naive(text)
        size = tokens + gateway.PROMPT_OVERHEAD_TOKENS
        return Planned(question, HOW_NEW, tokens, count.known, size * write_rate + output_usd,
                       gateway.worst_case_usd(prices, answers.MODEL, size, answers.MAX_TOKENS))

    order = visible_order(work)[:VISIBLE_SAMPLE]
    plan = Plan(hidden=[planned(q) for q in hidden_under_aria(work)], visible=[planned(q) for q in order],
                room_usd=room_usd)
    while plan.visible and not plan.fits:  # from the end of the seeded order; the hidden questions are never dropped
        plan.visible.pop()
        plan.dropped += 1
    return plan


class AriaCheck:
    def __init__(self, work: Workspace, client: GatewayClient):
        self.work, self.client = work, client
        self.ledger = client.ledger
        self.answers = work.store(measure.STORE_CHECK_ANSWERS)
        self.grades = work.store(measure.STORE_CHECK_GRADES)
        self.judged = work.store(measure.STORE_CHECK_JUDGE)
        self.results = measure.Results(work)

    def _store(self, question: dict, status: str, answer: str, tokens, calls: list, details: dict) -> str:
        key = metered.answer_key(question["qid"], LEVEL, 0)
        self.answers.put(key, {"qid": question["qid"], "page": question["page"], "level": LEVEL, "run": 0,
                               "status": status, "answer": answer, "need_more": False, "delivered_tokens": tokens,
                               "second_tokens": None, "calls": calls, "details": details})
        self.ledger.append(run=RUN, source=ev.SOURCE_P10, kind=ev.KIND_ANSWER_RECORDED, qid=question["qid"],
                           level=LEVEL, repeat=0, status=status, need_more=False, delivered_tokens=tokens,
                           carried=bool(details.get(KEY_CARRIED)))
        return key

    def _carry(self, question: dict) -> None:
        """The primary's answer and its final grade, under this level's key. No call."""
        source = metered.answer_key(question["qid"], answers.LEVEL_INERT, 0)
        record, grade = self.results.answers.get(source), self.results.grades.get(source)
        if not record or not grade:
            self._store(question, answers.STATUS_NO_DELIVERY, "", None, [], {})
            return
        key = self._store(question, record["status"], record["answer"], record["delivered_tokens"], [],
                          {KEY_CARRIED: answers.LEVEL_INERT})
        if grade["by"] != grading.BY_RULE:  # so the judge is not asked again about the same answer
            self.judged.put(key, {"verdict": grade["verdict"], "reply": {}, KEY_CARRIED: answers.LEVEL_INERT})
        self.grades.put(key, grade | {KEY_CARRIED: answers.LEVEL_INERT})

    def run(self, plan: Plan) -> int:
        pages = {p.id: p for p in self.work.pages}
        per_page: dict[str, int] = {}
        for item in plan.new_calls:
            per_page[item.question["page"]] = per_page.get(item.question["page"], 0) + 1
        done = 0
        for item in sorted(plan.items, key=lambda i: i.question["qid"]):
            question = item.question
            if self.answers.get(metered.answer_key(question["qid"], LEVEL, 0)):
                continue
            if item.how == HOW_CARRIED:
                self._carry(question)
            elif item.how == HOW_NO_DELIVERY:
                self._store(question, answers.STATUS_NO_DELIVERY, "", None, [], {})
            elif not item.counted or item.tokens > answers.MAX_DELIVERY_TOKENS:
                self._store(question, answers.STATUS_DOES_NOT_FIT, "", item.tokens if item.counted else None, [], {})
            else:
                key = metered.answer_key(question["qid"], LEVEL, 0)
                reply = answers.ask(self.client, LEVEL, self.work.text(pages[question["page"]], JOB), item.tokens,
                                    question["question"], key, shared=per_page[question["page"]] > 1)
                status, answer = answers.parse(reply, LEVEL)
                self._store(question, status, answer, item.tokens, [reply.summary()], {})
                done += 1
        return done

    def grade(self) -> dict:
        return metered.grade_store(self.work, self.client, self.work.store(metered.STORE_QUESTIONS), self.answers,
                                   self.grades, self.judged, agreement_sample=0)


def main(argv: list[str]) -> int:
    refuse_provider_key()
    work = Workspace()
    if not work.store(metered.STORE_ANSWERS).items():
        print("no answers stored yet: this check follows the main run")
        return 2
    if not all(work.outcome(p, JOB).status != transforms.STATUS_NOT_RUN for p in work.pages):
        print(f"{JOB} has not run over the corpus yet: `make p10-model-free` first")
        return 2
    ledger = work.ledger()
    spend = budget.LedgerSpend(ledger_path())
    before = spend.total()
    go = "--go" in argv
    probe = GatewayClient(ledger, soft_stop=None)
    up = probe.reachable()
    counter = TokenCounter(probe if up else None, work.state / "cache" / "tokens.jsonl", ledger)
    plan = make_plan(work, counter, probe.prices, budget.REVIEW2_CAP_USD - before)
    print(f"plan: {plan.counts()}; cap on the ledger's running total ${budget.REVIEW2_CAP_USD:.2f}, "
          f"${before:.4f} spent so far")
    if not go:
        print("dry run: no call made. Start the gateway with scripts/start_gateway.sh --review2, then pass --go."
              + ("" if up else " The gateway is down, so new deliveries are sized as characters over four."))
        return 0
    if not up:
        print("the gateway is not answering on loopback: scripts/start_gateway.sh --review2")
        return 2
    if not plan.fits:
        print("the hidden questions alone do not fit the cap: nothing runs")
        return 2
    stop = budget.SoftStop(spend, budget.REVIEW2_CAP_USD, plan.margin_usd)
    check = AriaCheck(work, GatewayClient(ledger, stop))
    stopped = ""
    try:
        print(f"answers: {check.run(plan)} calls")
        print(f"grading: {check.grade()}")
    except BudgetStop as stop_reason:
        stopped = str(stop_reason)
    print(f"this round spent ${spend.total() - before:.4f}; ledger total ${spend.total():.4f} of "
          f"${budget.REVIEW2_CAP_USD:.2f}" + (f"; STOPPED: {stopped}" if stopped else ""))
    if not stopped:
        metrics = measure.aria_check(work, counter) | {"plan": plan.counts()}
        print(f"record: {measure.sign_and_write(RECORD_NAME, work, metrics, measure.ledgers_of(work))}")
    return 1 if stopped else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
