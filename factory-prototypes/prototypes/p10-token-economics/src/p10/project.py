"""The projection for the full run (record `p10-metered-calls-from-a-host-process`, point 7, as amended).

Page sizes are heavy-tailed, so ten pages' average cost says little about a hundred. Every planned page is priced
from its own token counts, which are known for the whole corpus. The pilot supplies only what counting cannot: output
tokens per call, the prompt's fixed overhead, how many questions survive the checks, how often a minimal delivery asks
for more, and a correction factor per step (what the pilot's completed pages cost against what this model says they
should have cost).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from factory.gateway import PriceTable
from p10 import answers, budget, client, corpus, reader, sections

FILE = "projection.json"
STEP_QUESTIONS = "questions"
STEP_JUDGE = "judge"
STEP_REPEATS = "repeats"
JUDGE_UNIT = "judge-batch"
SHARED_LEVELS = (answers.LEVEL_RAW, answers.LEVEL_MARKDOWN, answers.LEVEL_INERT)
EXTRACT_LEVELS = (answers.LEVEL_EXTRACT, answers.LEVEL_EXTRACT_SONNET)
REPEAT_EXTRA_RUNS = 2
READER_HAIKU = f"{reader.STEP}:{client.MODEL_HAIKU}"
READER_SONNET = f"{reader.STEP}:{client.MODEL_SONNET}"
SHAPE_PER_QUESTION = "per-question"
SHAPE_PER_PAGE = "per-page"
CUT_SHAPE = "one call per page at R0, RM and R1 (adds the caveat of record p10-questions-answers-and-grading, point 3)"
CUT_RAW = "raw-HTML subsample from 30 pages to 15"
CUT_SONNET_READER = "Sonnet reader from 100 questions to 50"
CUT_REPEATS = "repeats from two extra runs to one"
CUT_PAGES = "question pages from 100 to 75"


def answer_step(level: str, second: bool = False) -> str:
    return f"{answers.STEP_SECOND if second else answers.STEP}:{level}"


@dataclass
class Rates:
    """What only a metered run can tell. The defaults are guesses, used for a step the pilot did not reach."""

    output_tokens: dict = field(default_factory=dict)  # step -> mean output tokens per call
    overhead_tokens: dict = field(default_factory=dict)  # step -> mean input tokens beyond the content
    kept_per_page: float = 2.6
    need_more: dict = field(default_factory=dict)  # level -> share of answers that asked for more
    section_tokens: float = 1500.0
    extract_tokens: float = 500.0
    judge_usd_per_answer: float = 0.002
    factor: dict = field(default_factory=dict)  # step -> actual over modelled, on the pilot's completed pages
    measured_steps: list = field(default_factory=list)
    DEFAULT_OUTPUT = 900.0
    DEFAULT_OVERHEAD = 400.0
    DEFAULT_NEED_MORE = 0.2

    def out(self, step: str) -> float:
        return self.output_tokens.get(step, self.DEFAULT_OUTPUT)

    def over(self, step: str) -> float:
        return self.overhead_tokens.get(step, self.DEFAULT_OVERHEAD)

    def more(self, level: str) -> float:
        return self.need_more.get(level, self.DEFAULT_NEED_MORE)


@dataclass(frozen=True)
class PageTokens:
    dump: int
    markdown: int  # 0 when the conversion failed
    inert: int
    raw: int  # 0 when the page is not in the raw-HTML subsample
    kept: float  # questions that passed the checks, or the pilot's mean when not yet written


def page_model(page: PageTokens, rates: Rates, prices: PriceTable, shape: str = SHAPE_PER_QUESTION,
               sonnet_reader: bool = True) -> dict[str, float]:
    """What one page should cost per step, in dollars, before any correction factor."""
    sonnet, haiku = prices.models[client.MODEL_SONNET], prices.models[client.MODEL_HAIKU]
    million = 1_000_000
    k = page.kept
    costs: dict[str, float] = {}

    def call(step: str, tokens: float, price: dict, rate: str = "input") -> float:
        return ((tokens + rates.over(step)) * price[rate] + rates.out(step) * price["output"]) / million

    costs[STEP_QUESTIONS] = call(STEP_QUESTIONS, page.dump, sonnet)
    for level, tokens in ((answers.LEVEL_RAW, page.raw), (answers.LEVEL_MARKDOWN, page.markdown),
                          (answers.LEVEL_INERT, page.inert)):
        step = answer_step(level)
        if not tokens or tokens > answers.MAX_DELIVERY_TOKENS or k <= 0:
            costs[step] = 0.0
        elif shape == SHAPE_PER_PAGE:
            costs[step] = ((tokens + rates.over(step)) * sonnet["input"] + k * rates.out(step) * sonnet["output"]) / million
        else:
            later = (tokens * sonnet["cache_read"] + rates.over(step) * sonnet["input"]
                     + rates.out(step) * sonnet["output"]) / million
            costs[step] = call(step, tokens, sonnet, "cache_write") + (k - 1) * later
    inert_fits = 0 < page.inert <= answers.MAX_DELIVERY_TOKENS
    step = answer_step(answers.LEVEL_SECTIONS)
    costs[step] = k * call(step, min(rates.section_tokens, page.inert), sonnet)
    second = answer_step(answers.LEVEL_SECTIONS, second=True)
    costs[second] = k * rates.more(answers.LEVEL_SECTIONS) * call(second, page.inert, sonnet) if inert_fits else 0.0
    reads = page.inert + client.PROMPT_OVERHEAD_TOKENS <= client.HAIKU_INPUT_CEILING and k > 0
    if reads:
        later = (page.inert * haiku["cache_read"] + rates.over(READER_HAIKU) * haiku["input"]
                 + rates.out(READER_HAIKU) * haiku["output"]) / million
        costs[READER_HAIKU] = call(READER_HAIKU, page.inert, haiku, "cache_write") + (k - 1) * later
        step = answer_step(answers.LEVEL_EXTRACT)
        costs[step] = k * call(step, rates.extract_tokens, sonnet)
        second = answer_step(answers.LEVEL_EXTRACT, second=True)
        costs[second] = k * rates.more(answers.LEVEL_EXTRACT) * call(second, page.inert, sonnet)
    else:
        costs[READER_HAIKU] = costs[answer_step(answers.LEVEL_EXTRACT)] = 0.0
        costs[answer_step(answers.LEVEL_EXTRACT, second=True)] = 0.0
    if sonnet_reader and k > 0 and inert_fits:
        costs[READER_SONNET] = call(READER_SONNET, page.inert, sonnet)
        step = answer_step(answers.LEVEL_EXTRACT_SONNET)
        second = answer_step(answers.LEVEL_EXTRACT_SONNET, second=True)
        costs[step] = call(step, rates.extract_tokens, sonnet)
        costs[second] = rates.more(answers.LEVEL_EXTRACT_SONNET) * call(second, page.inert, sonnet)
    answered = k * (2 + 2 + (1 if page.raw else 0)) + (1 if sonnet_reader else 0)
    costs[STEP_JUDGE] = answered * rates.judge_usd_per_answer
    return costs


def repeat_model(page: PageTokens, rates: Rates, prices: PriceTable, runs: int = REPEAT_EXTRA_RUNS) -> float:
    """The extra runs at R1, R2 and R3 for one repeat page (the reader is called again for R3)."""
    one = page_model(PageTokens(page.dump, 0, page.inert, 0, page.kept), rates, prices, sonnet_reader=False)
    steps = [answer_step(answers.LEVEL_INERT), answer_step(answers.LEVEL_SECTIONS),
             answer_step(answers.LEVEL_SECTIONS, second=True), READER_HAIKU, answer_step(answers.LEVEL_EXTRACT),
             answer_step(answers.LEVEL_EXTRACT, second=True)]
    return runs * (sum(one[s] * rates.factor.get(s, 1.0) for s in steps) + 3 * page.kept * rates.judge_usd_per_answer)


def total(pages: dict[str, PageTokens], repeat_ids: list[str], rates: Rates, prices: PriceTable, *,
          shape: str = SHAPE_PER_QUESTION, raw_share: float = 1.0, sonnet_share: float = 1.0,
          repeat_runs: int = REPEAT_EXTRA_RUNS, page_share: float = 1.0) -> dict:
    """The full plan's cost per step. The shares scale a step for a cut that takes a seeded half of its pages."""
    steps: dict[str, float] = {}
    for page in pages.values():
        for step, usd in page_model(page, rates, prices, shape).items():
            factor = 1.0 if (shape == SHAPE_PER_PAGE and step.split(":")[-1] in SHARED_LEVELS) else rates.factor.get(step, 1.0)
            steps[step] = steps.get(step, 0.0) + usd * factor
    for step in list(steps):
        level = step.split(":")[-1]
        if level == answers.LEVEL_RAW:
            steps[step] *= raw_share
        if step == READER_SONNET or level == answers.LEVEL_EXTRACT_SONNET:
            steps[step] *= sonnet_share
        steps[step] *= page_share
    steps[STEP_REPEATS] = sum(repeat_model(pages[i], rates, prices, repeat_runs) for i in repeat_ids if i in pages)
    return {"steps": {k: round(v, 4) for k, v in sorted(steps.items())}, "total_usd": round(sum(steps.values()), 2)}


def calibrate(events: list[dict], pages: dict[str, PageTokens], answer_records: dict, done: set[str],
              prices: PriceTable) -> Rates:
    """Rates from the pilot: its call events, its stored answers, and which pages it finished."""
    rates = Rates()
    out_sum: dict[str, list] = {}
    actual: dict[str, float] = {}
    for event in events:
        data = event["data"]
        step, usage = data["step"], data.get("usage") or {}
        if data.get("outcome", "").startswith("not-sent"):
            continue
        planned = page_of(data["unit"]) in pages or (step == STEP_JUDGE and data["unit"].startswith(JUDGE_UNIT))
        if not planned:  # a smoke test or anything else outside the plan says nothing about the plan's rates
            continue
        out_sum.setdefault(step, []).append(usage.get("output_tokens", 0))
        page = page_of(data["unit"])
        if page in done or step == STEP_JUDGE:
            actual[step] = actual.get(step, 0.0) + (data.get("cost_usd") or 0.0)
        content = _content_tokens(step, data["unit"], pages, answer_records)
        if content >= 0:
            inputs = sum(usage.get(k, 0) for k in client.USAGE_KEYS if k != "output_tokens")
            rates.overhead_tokens.setdefault(step, []).append(inputs - content)
    rates.output_tokens = {step: sum(v) / len(v) for step, v in out_sum.items() if v}
    rates.overhead_tokens = {step: max(sum(v) / len(v), 0.0) for step, v in rates.overhead_tokens.items() if v}
    rates.measured_steps = sorted(rates.output_tokens)
    first_run = [r for r in answer_records.values() if r["run"] == 0]
    for level in (answers.LEVEL_SECTIONS, *EXTRACT_LEVELS):
        records = [r for r in first_run if r["level"] == level]
        if records:
            rates.need_more[level] = sum(r["need_more"] for r in records) / len(records)
    delivered = lambda level: [r["delivered_tokens"] for r in first_run  # noqa: E731
                               if r["level"] == level and r["delivered_tokens"]]
    if delivered(answers.LEVEL_SECTIONS):
        rates.section_tokens = sum(delivered(answers.LEVEL_SECTIONS)) / len(delivered(answers.LEVEL_SECTIONS))
    if delivered(answers.LEVEL_EXTRACT):
        rates.extract_tokens = sum(delivered(answers.LEVEL_EXTRACT)) / len(delivered(answers.LEVEL_EXTRACT))
    finished = [pages[i] for i in sorted(done) if i in pages]
    if finished:
        rates.kept_per_page = sum(p.kept for p in finished) / len(finished)
        graded = [r for r in first_run if r["page"] in done]
        if graded and actual.get(STEP_JUDGE):
            rates.judge_usd_per_answer = actual[STEP_JUDGE] / len(graded)
        modelled: dict[str, float] = {}
        for page in finished:
            for step, usd in page_model(page, rates, prices).items():
                modelled[step] = modelled.get(step, 0.0) + usd
        rates.factor = {step: round(actual[step] / modelled[step], 3) for step in modelled
                        if step != STEP_JUDGE and modelled[step] > 0 and actual.get(step)}
    return rates


def _content_tokens(step: str, unit: str, pages: dict[str, PageTokens], answer_records: dict) -> float:
    """The counted size of what a call carried besides its prompt, or -1 when this function cannot tell."""
    page = pages.get(page_of(unit))
    if page is None:
        return -1
    if step == STEP_QUESTIONS:
        return page.dump
    if step.startswith(reader.STEP) or step.startswith(answers.STEP_SECOND):
        return page.inert
    level = step.split(":")[-1]
    by_level = {answers.LEVEL_RAW: page.raw, answers.LEVEL_MARKDOWN: page.markdown, answers.LEVEL_INERT: page.inert}
    if level in by_level:
        return by_level[level] or -1
    record = answer_records.get(unit)
    return record["delivered_tokens"] if record and record.get("delivered_tokens") else -1


def page_of(unit: str) -> str:
    return unit.split("#")[0].split("|")[0]


def projection(pages: dict[str, PageTokens], plan_subsets: dict, rates: Rates, spent_usd: float,
               done: set[str], prices: PriceTable | None = None) -> dict:
    prices = prices or PriceTable()
    repeats = plan_subsets[corpus.PURPOSE_REPEATS]
    base = total(pages, repeats, rates, prices)
    cuts = []
    settings: dict = {}
    for name, change in ((CUT_SHAPE, {"shape": SHAPE_PER_PAGE}), (CUT_RAW, {"raw_share": 0.5}),
                         (CUT_SONNET_READER, {"sonnet_share": 0.5}), (CUT_REPEATS, {"repeat_runs": 1}),
                         (CUT_PAGES, {"page_share": 0.75})):
        settings |= change
        cuts.append({"cut": name, "total_usd_after": total(pages, repeats, rates, prices, **settings)["total_usd"]})
    return {"method": "every planned page priced from its token counts; per-call rates from the pilot",
            "pages": len(pages), "pilot_pages_finished": len(done), "pilot_spent_usd": round(spent_usd, 4),
            "steps": base["steps"], "total_usd": base["total_usd"], "cap_usd": budget.HARD_CAP_USD,
            "within_cap": base["total_usd"] <= budget.HARD_CAP_USD,
            "rates": {"output_tokens": {k: round(v) for k, v in rates.output_tokens.items()},
                      "overhead_tokens": {k: round(v) for k, v in rates.overhead_tokens.items()},
                      "kept_per_page": round(rates.kept_per_page, 2),
                      "need_more": {k: round(v, 3) for k, v in rates.need_more.items()},
                      "section_tokens": round(rates.section_tokens), "extract_tokens": round(rates.extract_tokens),
                      "judge_usd_per_answer": round(rates.judge_usd_per_answer, 5), "factor": rates.factor,
                      "measured_steps": rates.measured_steps},
            "cuts_in_order_cumulative": cuts}


def render(result: dict) -> str:
    lines = [f"projection for the full run ({result['pages']} pages; rates from {result['pilot_pages_finished']} "
             f"finished pilot pages; pilot spent ${result['pilot_spent_usd']:.2f}):"]
    factors = result["rates"]["factor"]
    for step, usd in result["steps"].items():
        note = f"  (pilot actual/modelled {factors[step]})" if step in factors else ""
        lines.append(f"  {step:36s} ${usd:7.2f}{note}")
    lines.append(f"  total ${result['total_usd']:.2f} against a cap of ${result['cap_usd']:.0f}: "
                 + ("within the cap, the run may continue." if result["within_cap"]
                    else "OVER the cap. Stop and report."))
    lines.append("  cuts, in order, cumulative:")
    for cut in result["cuts_in_order_cumulative"]:
        lines.append(f"    ${cut['total_usd_after']:6.2f} after: {cut['cut']}")
    return "\n".join(lines)
