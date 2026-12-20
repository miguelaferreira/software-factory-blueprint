"""The whole flow on a small synthetic corpus: transforms in the sandbox, then every metered step against a scripted
model, then the measurement records and their signatures. No network, no model, no spend."""

import hashlib
import json
from types import SimpleNamespace

import pytest

from factory import events as ev
from factory import verify
from conftest import needs_third_party
from fakes import ScriptedClient
from fakes import INVENTED_SNIPPET
from p10 import (answers, aria, catalogue, checks, client, corpus, forged, grading, measure, metered, project,
                 questions, resandbox, run, transforms)
from p10.counting import TokenCounter
from p10.pipeline import USEFUL, Workspace, choose_primary

pytestmark = pytest.mark.unit

PAGES = 6
TOPIC = "frobctl queue"
FUNCTION_PREFIX = "drain_release"
PAGE_WORD = "frobctl"
ANOTHER_PROFILE = SimpleNamespace(profile_hash="0" * 64)
STEP_R1 = project.answer_step(answers.LEVEL_INERT)
STEP_RM = project.answer_step(answers.LEVEL_MARKDOWN)
HIDDEN_NOTE = "This panel is for the other package manager and is not shown until its tab is picked by the reader."
HIDE_BY_ATTRIBUTE = "hidden"
STALE_MARK = "\nstale\n"  # appended to one stored text, to stand for output an older transform left
HIDE_BY_ARIA = 'aria-hidden="true"'  # on the first pages: the rule review round 2 checks
ARIA_PAGES = 3  # with these, the seeded draw of kinds still asks every kind, on pages hidden either way
ARIA_CLASS_FIXTURE = "aria-hidden-class-hide.html"
TEMPLATE = """<!doctype html><html><head><meta charset="utf-8"><title>frobctl {n} reference</title>
<script>var analytics = {n};</script></head><body>
<nav><ul><li><a href="/">Home</a></li><li><a href="/install">Install</a></li></ul></nav>
<main><h1>frobctl {n} reference</h1>
<p>The frobctl tool manages frob queues for release {n}. It reads its settings from a file named frob.toml in the
project folder, and every command accepts the same global options described on this page.</p>
<h2>Install</h2>
<div role="tabpanel"><pre><code class="language-bash">pip install frobctl=={n}.4.1</code></pre></div>
<div role="tabpanel" {hide}><p>{hidden_note}</p><p>With the other tool the package is added as shown here, and
the lock file is written next to the project file in the same step.</p>
<pre><code class="language-bash">uv add frobctl=={n}.4.1 --frozen-lock-{n}</code></pre></div>
<h2>Commands</h2>
<p>Run the drain command to empty a queue. The default timeout is {timeout} seconds for release {n}.</p>
<table><thead><tr><th>Flag name</th><th>Default value</th><th>Meaning of the flag</th></tr></thead><tbody>
<tr><td>--timeout</td><td>{timeout}</td><td>Seconds to wait for a drain to finish</td></tr>
<tr><td>--retries</td><td>{retries} attempts</td><td>Attempts before giving up on the queue</td></tr>
<tr><td>--batch-size</td><td>{batch} items</td><td>Items taken from the queue in one step</td></tr></tbody></table>
<h2>Python API</h2>
<pre><code class="language-python">def drain_release_{n}(queue, timeout={timeout}):
    return queue.empty(timeout)</code></pre>
<p>Older versions are listed in the changelog. This paragraph only makes the page long enough to count as useful:
the inert text of a page has to be longer than five hundred characters before any question is written about it.</p>
</main><footer><p>Copyright the frob authors.</p></footer></body></html>
"""


def marked_page(page_id: str) -> bool:
    """Whether a synthetic page hides its tab panel with `aria-hidden` (the first ones) or the `hidden` attribute."""
    return int(page_id.split("-")[1]) <= ARIA_PAGES


def build_corpus(state_dir, tmp_path, monkeypatch):
    manifest_path = tmp_path / "manifest.json"
    monkeypatch.setattr(corpus, "MANIFEST", manifest_path)
    rows = []
    classes = [catalogue.CLASS_REFERENCE, catalogue.CLASS_TUTORIAL, catalogue.CLASS_API]
    for n in range(1, PAGES + 1):
        html = TEMPLATE.format(n=n, timeout=40 + n, retries=n + 2, batch=10 * n, hidden_note=HIDDEN_NOTE,
                               hide=HIDE_BY_ARIA if marked_page(f"page-{n:02d}") else HIDE_BY_ATTRIBUTE).encode()
        digest = hashlib.sha256(html).hexdigest()
        corpus.object_path(digest).write_bytes(html)
        rows.append({"id": f"page-{n:02d}", "url": f"https://docs.example.test/frobctl/{n}", "class": classes[n % 3],
                     "outcome": ev.FETCH_FETCHED, "final_url": f"https://docs.example.test/frobctl/{n}",
                     "sha256": digest, "size": len(html), "charset": "utf-8", "content_type": "text/html",
                     "redirects": [], "status": 200})
    rows.append({"id": "page-gone", "url": "https://docs.example.test/gone", "class": catalogue.CLASS_API,
                 "outcome": ev.FETCH_HTTP_STATUS, "final_url": "", "sha256": "", "size": 0})
    corpus.save_manifest({"sources_sha256": "test", "rows": rows})


def scripted_questions(page_id: str, kinds: list[str]) -> list[dict]:
    n = int(page_id.split("-")[1])
    timeout = 40 + n
    bank = {
        questions.KIND_PROSE: ("How long does emptying a queue wait before it gives up?", questions.TYPE_VALUE,
                               str(timeout), str(timeout), f"The default timeout is {timeout} seconds for release {n}."),
        questions.KIND_CODE: ("What is the Python function for emptying a queue called?", questions.TYPE_IDENTIFIER,
                              f"{FUNCTION_PREFIX}_{n}", f"{FUNCTION_PREFIX}_{n}", f"def {FUNCTION_PREFIX}_{n}(queue, timeout={timeout}):"),
        questions.KIND_TABLE: ("How many things are taken from the queue per step?", questions.TYPE_VALUE,
                               f"{10 * n} items", f"{10 * n} items", f"{10 * n} items"),
        questions.KIND_HIDDEN: ("Which extra option is passed when adding the package with the other tool?",
                                questions.TYPE_IDENTIFIER, f"--frozen-lock-{n}", f"--frozen-lock-{n}",
                                f"uv add frobctl=={n}.4.1 --frozen-lock-{n}"),
        questions.KIND_UNANSWERABLE: ("Which environment variable turns on verbose logging?", questions.TYPE_NONE,
                                      "", "", ""),
    }
    out = []
    for index, kind in enumerate(kinds):
        question, answer_type, reference, must, quote = bank[kind]
        out.append({"question": f"{question} (page {n}, item {index})", "topic": TOPIC, "kind": kind,
                    "answer_type": answer_type, "reference": reference, "must_contain": must, "quote": quote})
    return out


@needs_third_party
def test_the_whole_flow_without_a_model(sandbox, state_dir, tmp_path, monkeypatch, capsys):
    committed = corpus.MANIFEST
    before = committed.read_bytes() if committed.exists() else None
    build_corpus(state_dir, tmp_path, monkeypatch)
    assert (committed.read_bytes() if committed.exists() else None) == before, "a test wrote the committed manifest"
    monkeypatch.setattr(measure, "MEASUREMENTS", tmp_path / "measurements")
    monkeypatch.setenv(run.RECORD_ENV, "1")

    assert run.main() == 0  # no gateway is running: transforms and fixtures still run, counts are not invented
    printed = capsys.readouterr().out
    assert "sandbox self-test" in printed and "the gateway is not running" in printed
    assert PAGE_WORD not in printed, "page text must never be printed"
    work = Workspace()
    assert len(work.pages) == PAGES and work.primary in transforms.INERT_CANDIDATES
    assert all(work.usefulness(page, work.primary) == USEFUL for page in work.pages)
    model_free = sorted(p.name for p in (tmp_path / "measurements").glob("*.json") if "manifest" not in p.name)
    assert sorted(n.split("-p10-")[1] for n in model_free) == sorted(
        ["m6-transform.json", "core-size.json", "m2-empty-without-javascript.json", "m1-token-ratios-pages.json"])
    assert verify.main(str(tmp_path / "measurements")) == 0, "every record must verify against its signature"

    ledger = work.ledger()
    scripted = ScriptedClient(ledger, {})
    counter = TokenCounter(scripted, work.state / "cache" / "tokens.jsonl", ledger)

    # M6 says where its timings come from, and carries CPU under the profile in force once that was measured.
    timing = measure.m6(work, counter, {}, sandbox)["per_transform"][transforms.JOB_STDLIB]
    assert timing["timings_from"] == measure.TIMINGS_STORED and measure.CPU_UNDER_PROFILE_IN_FORCE not in timing
    check = resandbox.compare(work, sandbox)
    assert check["differences"] == [] and check["runs"] > 0, "the same profile gives the same outputs"
    (work.state / measure.RESANDBOX_FILE).write_text(json.dumps(check))
    timing = measure.m6(work, counter, {}, sandbox)["per_transform"][transforms.JOB_STDLIB]
    assert timing[measure.CPU_UNDER_PROFILE_IN_FORCE]["n"] == PAGES
    assert measure.sandbox_conditions(work, sandbox)["stored_outputs_checked_under_this_profile"]["differences"] == 0
    assert measure.profile_check(work, ANOTHER_PROFILE) == {}, "a check made under another profile says nothing"

    plan = metered.Plan(work, counter)
    assert plan.summary()["usable"] == PAGES and plan.screened == {}
    for page_id, kinds in plan.kinds.items():
        scripted.written[page_id] = scripted_questions(page_id, kinds)
    assert questions.KIND_HIDDEN in {k for kinds in plan.kinds.values() for k in kinds}

    runner = metered.Runner(work, scripted, counter, plan)
    for page in plan.pages(corpus.PURPOSE_QUESTIONS):
        runner.page(page)
    for page in plan.pages(corpus.PURPOSE_REPEATS):
        runner.repeats(page)
    summary = runner.grade()
    assert summary["unjudged"] == 0 and summary["graded"] == summary["answers"]

    results = measure.Results(work)
    kept = results.kept()
    assert len(kept) == 3 * PAGES, [q["drop"] for q in results.questions.values() if not q["kept"]]
    levels = {r["level"] for r in results.answers.values()}
    assert levels == {answers.LEVEL_RAW, answers.LEVEL_MARKDOWN, answers.LEVEL_INERT, answers.LEVEL_SECTIONS,
                      answers.LEVEL_EXTRACT, answers.LEVEL_EXTRACT_SONNET}
    assert {r["run"] for r in results.answers.values()} == {0, 1, 2}

    hidden = [q["qid"] for q in kept if q["kind"] == questions.KIND_HIDDEN]
    inert, markdown = results.graded(answers.LEVEL_INERT), results.graded(answers.LEVEL_MARKDOWN)
    assert hidden and not any(inert[q] for q in hidden), "inert text drops hidden tabs, so those answers are lost"
    assert all(markdown[q] for q in hidden), "the Markdown baseline keeps hidden tabs"
    unanswerable = [q["qid"] for q in kept if q["kind"] == questions.KIND_UNANSWERABLE]
    assert all(inert[q] for q in unanswerable)

    m3 = measure.m3(results)
    assert m3["levels"][answers.LEVEL_INERT]["accuracy"]["by_kind"][questions.KIND_HIDDEN]["share"] == 0.0
    assert m3["levels"][answers.LEVEL_MARKDOWN]["accuracy"]["all"]["share"] == 1.0
    assert m3["levels"][answers.LEVEL_SECTIONS]["need_more"]["k"] >= len(hidden)
    assert m3["spread"][answers.LEVEL_INERT]["runs"] == 3
    assert m3["spread"][answers.LEVEL_INERT]["verdict_changed_between_runs"]["k"] == 0
    assert m3["sections_ceiling_sweep_quote_recall"]["by_ceiling"]["2000"]["n"] > 0

    second_calls = [c for c in scripted.calls if c["step"].startswith(answers.STEP_SECOND)]
    assert second_calls and all(c["cached"][0] for c in second_calls)
    section_calls = [c for c in scripted.calls if c["step"] == f"{answers.STEP}:{answers.LEVEL_SECTIONS}"]
    assert section_calls and not any(c["cached"][0] for c in section_calls)
    assert all(c["effort"] == answers.EFFORT for c in section_calls)

    m4 = measure.m4(results)
    haiku = m4[client.MODEL_HAIKU]
    assert haiku["valid_output"]["share"] == 1.0
    assert haiku["dropped_not_verbatim"]["k"] == haiku["items"], "the scripted reader invents one snippet per extract"
    extracts = [e for e in results.extracts if e["valid"]]
    assert not any(INVENTED_SNIPPET in json.dumps(e["extract"]) for e in extracts)

    m5 = measure.m5(results)["by_class"]["all"]
    assert m5[answers.LEVEL_SECTIONS]["second_request_rate"] > 0
    assert "break_even_second_request_rate" in m5[answers.LEVEL_SECTIONS]
    assert m5[answers.LEVEL_INERT]["usd_per_correct"] > 0
    m7 = measure.m7(results)
    assert m7["judge_against_exact_string_rule"]["share"] == 1.0 and m7["graded_by"][grading.BY_RULE] > 0

    for path in measure.write_metered(work, counter):
        assert path.exists()
    assert verify.main(str(tmp_path / "measurements")) == 0

    # Review round 1's checks, on the same stores, with the same scripted model.
    assert checks.plan(work)["closed_book_questions"] == len(kept)
    round_one = checks.Checks(work, scripted, counter)
    assert round_one.closed_book() == len(kept) and round_one.closed_book() == 0, "a stored unit is not run twice"
    sample = checks.tab_sample(work)
    assert sum(q["kind"] == questions.KIND_HIDDEN for q in sample) == len(hidden)
    round_one.tab_panels()
    assert round_one.grade()["unjudged"] == 0
    round_one.rule_recheck()
    report = measure.bias_checks(work)
    assert report["closed_book"]["by_kind"][questions.KIND_PROSE]["share"] == 0.0, "the scripted model knows nothing"
    assert report["closed_book"]["by_kind"][questions.KIND_UNANSWERABLE]["share"] == 1.0
    assert "accuracy_over_questions_closed_book_got_wrong" not in report["closed_book"]
    tabs = report["tab_panels"]["hidden"]
    assert tabs["with_tab_panels"]["share"] == 1.0 and tabs["inert"]["share"] == 0.0, "kept tab panels answer them"
    assert tabs["paired"]["only_second"] == len(hidden)
    assert tabs["with_tab_panels"]["tokens_mean"] > tabs["inert"]["tokens_mean"]
    assert report["exact_string_rule"]["verdicts_changed"] == 0
    assert report["no_javascript_signal"]["pages_measured"] == PAGES
    assert not any(c["cached"][0] for c in scripted.calls if c["step"].endswith(answers.LEVEL_CLOSED_BOOK))

    rules = measure.hidden_question_rules(measure.Results(work))
    assert rules["hidden_questions"] == len(hidden)
    for label, row in rules["by_rule"].items():
        assert label.endswith(measure.TAB_PANEL_SUFFIX), "the synthetic pages hide their answer in a tab panel"
        assert row["correct"] == {answers.LEVEL_MARKDOWN: row["questions"], answers.LEVEL_INERT: 0,
                                  answers.LEVEL_INERT_TABS: row["questions"]}

    # Review round 2: the variant that keeps, under a label, what only `aria-hidden` hides.
    prices = client.PriceTable()
    marked = aria.hidden_under_aria(work)
    assert marked and len(marked) < len(hidden), "some hidden answers sit under aria-hidden, some under the attribute"
    assert all(marked_page(q["page"]) for q in marked)
    full = aria.make_plan(work, counter, prices, room_usd=1.0)
    assert full.fits and full.dropped == 0 and [item.how for item in full.hidden] == [aria.HOW_NEW] * len(marked)
    assert full.visible and all((item.how == aria.HOW_NEW) == marked_page(item.question["page"])
                                and (item.how == aria.HOW_CARRIED) != marked_page(item.question["page"])
                                for item in full.visible), "a page the variant does not change needs no call"
    tight = aria.make_plan(work, counter, prices, room_usd=full.expected_usd + full.margin_usd - 0.0001)
    assert tight.dropped >= 1 and tight.fits
    assert [i.question["qid"] for i in tight.visible] == [i.question["qid"] for i in full.visible][:len(tight.visible)]
    nothing = aria.make_plan(work, counter, prices, room_usd=0.0)
    assert not nothing.fits and nothing.visible == [] and len(nothing.hidden) == len(marked)
    round_two = aria.AriaCheck(work, scripted)
    judged_before = len(work.store(measure.STORE_CHECK_JUDGE).items())
    calls_before = len(scripted.calls)
    assert round_two.run(full) == len(full.new_calls) and round_two.run(full) == 0
    assert round_two.grade()["unjudged"] == 0
    asked = [c for c in scripted.calls[calls_before:] if c["step"].endswith(answers.LEVEL_INERT_ARIA)]
    assert len(asked) == len(full.new_calls)
    carried = [item for item in full.visible if item.how == aria.HOW_CARRIED]
    labelled = measure.aria_check(work, counter)
    under_aria = labelled["questions"]["hidden_under_aria_hidden"]
    assert under_aria["questions"] == len(marked) and under_aria["answers_carried_over"] == 0
    assert under_aria["labelled"]["share"] == 1.0 and under_aria["inert"]["share"] == 0.0
    assert under_aria["paired"]["only_second"] == len(marked) and under_aria["markdown"]["share"] == 1.0
    assert under_aria["supporting_quote_in_the_text"]["labelled"]["share"] == 1.0
    assert under_aria["supporting_quote_in_the_text"]["inert"]["share"] == 0.0
    seen = labelled["questions"]["visible"]
    assert seen["questions"] == len(full.visible) and seen["answers_carried_over"] == len(carried)
    assert seen["labelled"]["share"] == seen["inert"]["share"] == 1.0 and seen["paired"]["only_first"] == 0
    assert seen["on_new_calls_only"]["questions"] == len(full.visible) - len(carried)
    assert seen["on_new_calls_only"]["labelled"]["tokens_mean"] > seen["on_new_calls_only"]["inert"]["tokens_mean"]
    marked_pages = sum(marked_page(page.id) for page in work.pages)
    assert labelled["corpus"]["pages_whose_text_differs"] == marked_pages
    assert labelled["corpus"]["kept_under_the_label"]["pages"] == marked_pages
    assert labelled["corpus"]["tokens_over_primary_on_pages_that_differ"]["min"] > 1
    assert labelled["fixtures"]["by_fixture"][ARIA_CLASS_FIXTURE][transforms.JOB_STDLIB_ARIA] == run.fixtures.LABELLED
    assert labelled["fixtures"]["passes"][transforms.JOB_STDLIB_ARIA]
    assert len(work.store(measure.STORE_CHECK_JUDGE).items()) >= judged_before, "carried grades ask the judge nothing"
    visible_only = measure.bias_checks(work)["closed_book"]
    assert "accuracy_over_visible_questions_closed_book_got_wrong" not in visible_only, "below the threshold here"

    # Review round 3: every stored job again. A text may differ from the stored one only where the defuser counted
    # something; here one stored text is made stale, and it is the one difference and the one fault.
    first = work.pages[0]
    stored = transforms.derived_dir(transforms.JOB_STDLIB, first.sha256) / transforms.FILE_TEXT
    as_stored = stored.read_text()
    stored.write_text(as_stored + STALE_MARK)
    labels_check = forged.corpus(work, sandbox)
    stored.write_text(as_stored)
    assert labels_check["runs"] >= len(work.pages) * len(forged.TEXT_JOBS)
    assert labels_check["pages_changed"] == dict.fromkeys(forged.TEXT_JOBS, 0) | {transforms.JOB_STDLIB: 1}
    assert labels_check["changed_without_a_defusing"] == [f"{first.id} {transforms.JOB_STDLIB}"]
    assert labels_check["defused_totals"] == {} and labels_check["retention_changed"] == []
    assert labels_check["kept_questions_on_pages_the_primary_changes"] == sum(q["page"] == first.id for q in kept)
    assert len(forged.faults({"fixtures": {"passes": {}}, "corpus": labels_check})) == 1

    calls = ledger.events(run=metered.RUN, kind=ev.KIND_P10_CALL)
    assert calls == [], "the scripted client writes no call events; the projection is tested on synthetic ones below"
    harness_text = (work.state / "ledgers" / "harness.jsonl").read_text()
    assert FUNCTION_PREFIX not in harness_text and HIDDEN_NOTE not in harness_text, "ledgers keep no page text"


def test_the_primary_rule():
    stdlib, other = transforms.JOB_STDLIB, transforms.JOB_TRAFILATURA
    assert choose_primary({stdlib: True, other: False}, {stdlib: 0.5, other: 0.9})[0] == stdlib
    assert choose_primary({stdlib: False, other: True}, {stdlib: 0.9, other: 0.5})[0] == other
    assert choose_primary({stdlib: True, other: True}, {stdlib: 0.80, other: 0.90})[0] == other
    assert choose_primary({stdlib: True, other: True}, {stdlib: 0.89, other: 0.90})[0] == stdlib
    assert choose_primary({stdlib: False, other: False}, {})[0] == ""


def test_the_projection_prices_every_page_from_its_tokens_and_takes_rates_from_the_pilot():
    prices = client.PriceTable()
    small = project.PageTokens(dump=6_000, markdown=5_000, inert=4_000, raw=30_000, kept=3)
    large = project.PageTokens(dump=90_000, markdown=80_000, inert=60_000, raw=0, kept=3)
    huge = project.PageTokens(dump=90_000, markdown=160_000, inert=120_000, raw=400_000, kept=3)
    rates = project.Rates(output_tokens={STEP_R1: 500.0}, overhead_tokens={STEP_R1: 300.0})
    cost_small, cost_large = (project.page_model(p, rates, prices) for p in (small, large))
    sonnet = prices.models[client.MODEL_SONNET]
    expected = ((4_000 + 300) * sonnet["cache_write"] + 2 * (4_000 * sonnet["cache_read"] + 300 * sonnet["input"])
                + 3 * 500 * sonnet["output"]) / 1_000_000
    assert cost_small[STEP_R1] == pytest.approx(expected)
    assert cost_large[STEP_R1] > 5 * cost_small[STEP_R1], "a large page costs what its tokens say, not an average"
    over = project.page_model(huge, rates, prices)
    assert over[STEP_RM] == 0.0 and over[project.answer_step(answers.LEVEL_RAW)] == 0.0, "does not fit: no call"
    assert over[project.READER_HAIKU] == 0.0, "above the reader's ceiling: no extract"
    per_page = project.page_model(small, rates, prices, shape=project.SHAPE_PER_PAGE)
    assert per_page[STEP_R1] < cost_small[STEP_R1]

    pages = {f"p{i:02d}": small for i in range(8)} | {"p08": large, "p09": large}
    subsets = {corpus.PURPOSE_REPEATS: ["p00", "p08"]}
    base = project.projection(pages, subsets, rates, spent_usd=1.0, done={"p00"}, prices=prices)
    assert base["total_usd"] == pytest.approx(sum(base["steps"].values()), abs=0.01) and base["within_cap"]
    totals = [cut["total_usd_after"] for cut in base["cuts_in_order_cumulative"]]
    assert totals == sorted(totals, reverse=True) and totals[0] < base["total_usd"]
    doubled = project.Rates(output_tokens={STEP_R1: 500.0}, overhead_tokens={STEP_R1: 300.0}, factor={STEP_R1: 2.0})
    assert project.projection(pages, subsets, doubled, 1.0, {"p00"}, prices)["steps"][STEP_R1] == pytest.approx(
        2 * base["steps"][STEP_R1], rel=1e-3)
    assert "cuts, in order" in project.render(base)


def test_rates_come_from_the_pilots_ledger_and_answers():
    prices = client.PriceTable()
    pages = {"p00": project.PageTokens(dump=6_000, markdown=5_000, inert=4_000, raw=0, kept=2)}

    def event(step, unit, inputs, outputs, usd):
        return {"data": {"step": step, "unit": unit, "outcome": client.OUTCOME_OK, "cost_usd": usd,
                         "usage": {"input_tokens": inputs, "output_tokens": outputs}}}

    events = [event(STEP_R1, "p00#q1|R1|0", 4_350, 400, 0.02), event(STEP_R1, "p00#q2|R1|0", 4_250, 600, 0.01),
              event(project.STEP_QUESTIONS, "p00", 6_500, 2_000, 0.03),
              event(STEP_R1, "p99#q1|R1|0", 9_999, 9_999, 9.99)]
    records = {f"p00#q{i}|R2|0": {"run": 0, "level": answers.LEVEL_SECTIONS, "page": "p00", "need_more": i == 1,
                                   "delivered_tokens": 1_000 + 200 * i} for i in (1, 2)}
    rates = project.calibrate(events, pages, records, {"p00"}, prices)
    assert rates.output_tokens[project.STEP_QUESTIONS] == 2_000
    assert rates.output_tokens[STEP_R1] == 500, "a call for a page outside the plan is left out"
    assert rates.overhead_tokens[project.STEP_QUESTIONS] == 500
    assert rates.need_more[answers.LEVEL_SECTIONS] == 0.5 and rates.section_tokens == 1_300
    assert rates.kept_per_page == 2
    modelled = project.page_model(pages["p00"], rates, prices)[project.STEP_QUESTIONS]
    assert rates.factor[project.STEP_QUESTIONS] == pytest.approx(0.03 / modelled, abs=1e-3)
    assert rates.out("a-step-the-pilot-never-reached") == project.Rates.DEFAULT_OUTPUT


def test_core_size_counts_code_lines():
    from p10 import size
    sizes = size.sizes()
    assert set(sizes["core"]) == {"fetch control", "counting", "scoring"}
    assert 0 < sizes["core_total"] < 1500
