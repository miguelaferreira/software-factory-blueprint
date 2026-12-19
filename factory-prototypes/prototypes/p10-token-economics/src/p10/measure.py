"""P10's measurements, M1 to M7 and core size, each tagged with its conditions and written as a signed record.

Everything here is arithmetic over stored results: transform metadata, token counts, questions, answers, grades and
the ledgers. Nothing calls a model. Page text is read only to count it or to search it for a quote.
"""

from __future__ import annotations

import json
import platform
import time
from pathlib import Path

from factory import manifest
from factory.gateway import PriceTable
from factory.ledger import Ledger
from factory.measure import write_record
from p10 import (answers, catalogue, client, corpus, cost, counting, grading, judge, questions, reader, sections,
                 size, stats, transforms, turns, verbatim)
from p10.pipeline import EMPTY_CHARS, USEFUL, Workspace
from p10.state import MEASUREMENTS, PROTOTYPE, ROOT, factory_state

GUESS_RATIO = {"raw": 10, "inert": 2, "extract": 0.5}  # the pipeline doc's guess, raw : inert : extract
PAGE_LEVELS = {"RM": transforms.JOB_MARKDOWN, "R1-stdlib": transforms.JOB_STDLIB,
               "R1-stdlib-tabs": transforms.JOB_STDLIB_TABS, "R1-stdlib-main": transforms.JOB_STDLIB_MAIN,
               "R1-trafilatura": transforms.JOB_TRAFILATURA}
CROSS_MODEL_PAGES = 20
ALL = "all"
OPERATOR_GRADES = "operator-grades.json"
RESANDBOX_FILE = "resandbox.json"  # written by p10.resandbox
TIMINGS_STORED = "the stored runs, timed when each output was first produced; the profile they ran under was not recorded"
CPU_UNDER_PROFILE_IN_FORCE = "cpu_seconds_under_profile_in_force"
RECORD_HIDDEN_RULES = "hidden-question-rules"
RULE_NOT_LOCATED = "quote-not-located"
TAB_PANEL_SUFFIX = "+tabpanel"  # as the dump that names rules writes it
STORE_CHECK_ANSWERS = "check-answers"  # review round 1: closed book and tab panels
STORE_CHECK_GRADES = "check-grades"
STORE_CHECK_JUDGE = "check-judge"
STORE_RULE_RECHECK = "rule-recheck"
VISIBLE_KINDS = (questions.KIND_PROSE, questions.KIND_CODE, questions.KIND_TABLE)
RECORD_ARIA = "aria-hidden-check"
RECORD_BIAS_CHECKS = "bias-checks"
HIDDEN_ARIA_RULE = "aria-hidden"  # as the transform's meta names the rule
KEY_ARIA_KEPT = "aria_hidden_kept"  # the labelling variant's count of what it kept
KEY_CARRIED = "carried_from"  # an answer taken from another level because the delivery is the same bytes
MODEL_FREE_FILE = "model-free.json"  # written by p10.run: the fixture table among other things
CLOSED_BOOK_THRESHOLD = 0.20


# -- conditions and signing ----------------------------------------------------------------------------------------


def sandbox_conditions(work: Workspace, sandbox=None) -> dict:
    """The parser sandbox every delivery came through, and whether the stored outputs were checked under the
    profile now in force (record `p10-fetch-deadline-and-conditions`)."""
    if sandbox is None:
        from adapters.parser_sandbox.macos_sandbox_exec.adapter import MacosSandboxExec
        sandbox = MacosSandboxExec()
    out = {"name": sandbox.name, "version": sandbox.version, "profile_sha256": sandbox.profile_hash,
           "transform_cache_versions": dict(transforms.EPOCHS), "stored_outputs_checked_under_this_profile": None}
    check = profile_check(work, sandbox)
    if check:
        out["stored_outputs_checked_under_this_profile"] = {"runs": check["runs"],
                                                            "differences": len(check["differences"])}
    return out


def profile_check(work: Workspace, sandbox=None) -> dict:
    """What `p10.resandbox` stored, if it was for the profile now in force; empty otherwise."""
    if sandbox is None:
        from adapters.parser_sandbox.macos_sandbox_exec.adapter import MacosSandboxExec
        sandbox = MacosSandboxExec()
    try:
        check = json.loads((work.state / RESANDBOX_FILE).read_text())
        if check.get("profile_hash") == sandbox.profile_hash and "runs" in check and "differences" in check:
            return check
    except (OSError, ValueError):
        pass
    return {}


def conditions(work: Workspace, sandbox=None) -> dict:
    """The tags every P10 record carries."""
    versions = {}
    for job in (transforms.JOB_STDLIB, transforms.JOB_TRAFILATURA, transforms.JOB_MARKDOWN, transforms.JOB_DUMP):
        version = next((work.meta(p, job).get("transform_version") for p in work.pages if work.ok(p, job)), None)
        versions[job] = version or "not run"
    machine = manifest.machine_class()
    return {
        "prototype": PROTOTYPE,
        "machine": machine,
        "macos": machine["os_version"],
        "python": platform.python_version(),
        "factory_setup": manifest.git_state(ROOT),
        "corpus_manifest_sha256": work.seed,
        "sources_sha256": catalogue.sources_hash() if catalogue.SOURCES.exists() else "",
        "transforms": versions,
        "primary_inert_transform": work.primary,
        "sandbox": sandbox_conditions(work, sandbox),
        "section_ceiling_tokens": sections.CEILING_TOKENS,
        "section_matcher": f"bm25 k1={sections.K1} b={sections.B} heading-weight={sections.HEADING_WEIGHT}",
        "reader": {"models": [client.MODEL_HAIKU, client.MODEL_SONNET], "effort": reader.EFFORT,
                   "prompt": reader.PROMPT_VERSION},
        "question_writer": {"model": questions.MODEL, "effort": questions.EFFORT, "prompt": questions.PROMPT_VERSION},
        "answerer": {"model": answers.MODEL, "effort": answers.EFFORT, "prompt": answers.PROMPT_VERSION},
        "judge": {"model": judge.MODEL, "effort": judge.EFFORT, "prompt": judge.PROMPT_VERSION},
        "token_counting": {"method": counting.METHOD, "model": client.MODEL_SONNET},
        "api_version": client.API_VERSION,
        "price_table": PriceTable().version,
        "empty_threshold_chars": EMPTY_CHARS,
        "fallback_model": "none",
        "batches_api": "not used (the gateway does not forward it)",
    }


def sign_and_write(name: str, work: Workspace, metrics: dict, ledgers: dict[str, Ledger | Path], sandbox=None) -> Path:
    session = time.strftime("%Y%m%dT%H%M%S") + f"-p10-{name}"
    heads = {}
    for label, source in ledgers.items():
        ledger = source if isinstance(source, Ledger) else (Ledger(source) if Path(source).exists() else None)
        if ledger is not None:
            heads[label] = {"head": ledger.head, "entries": len(ledger.events())}
    record = {"session": session, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "measurement": name, "conditions": conditions(work, sandbox), "metrics": metrics, "ledgers": heads}
    key = manifest.OperatorKey(factory_state() / "keys").ensure()
    record["operator_key"] = {"fingerprint": key.fingerprint(), "public_key": key.public.read_text().strip()}
    path, signature = manifest.write_signed(record, factory_state() / "manifests" / f"{session}.json", key)
    MEASUREMENTS.mkdir(parents=True, exist_ok=True)
    (MEASUREMENTS / f"{path.stem}.manifest.json").write_text(path.read_text())
    (MEASUREMENTS / f"{path.stem}.manifest.json.sig").write_text(signature.read_text())
    record["manifest"] = {"path": f"{path.stem}.manifest.json", "signature": signature.read_text()}
    return write_record(MEASUREMENTS, f"p10-{name}", record)


def ledgers_of(work: Workspace) -> dict[str, Path]:
    folder = work.state / "ledgers"
    return {"harness": folder / "harness.jsonl", "gateway": folder / "gateway.jsonl", "fetch": folder / "fetch.jsonl"}


# -- model-free pieces ---------------------------------------------------------------------------------------------


def known(count: counting.Count):
    """A count as a measurement value: the number, or JSON null when it is not known."""
    return count.tokens if count.known else None


def by_class(work: Workspace) -> dict[str, list]:
    groups: dict[str, list] = {ALL: list(work.pages)}
    for page in work.pages:
        groups.setdefault(page.source_class, []).append(page)
    return groups


def retention_shares(work: Workspace, jobs: tuple[str, ...] = transforms.RETENTION_OF) -> dict[str, float]:
    """Per transform, the share of the corpus's visible code blocks and table cells its text still has."""
    shares = {}
    for job in jobs:
        kept = visible = 0
        for page in work.pages:
            meta = transforms.read_meta(transforms.derived_dir(f"{transforms.JOB_RETENTION}-{job}", page.sha256))
            kept += meta.get("pre_kept", 0) + meta.get("cells_kept", 0)
            visible += meta.get("pre_visible", 0) + meta.get("cells_visible", 0)
        shares[job] = round(kept / visible, 4) if visible else 0.0
    return shares


def usefulness_counts(work: Workspace, job: str) -> dict:
    out: dict = {"total": {}, "by_class": {}}
    for page in work.pages:
        verdict = work.usefulness(page, job)
        out["total"][verdict] = out["total"].get(verdict, 0) + 1
        group = out["by_class"].setdefault(page.source_class, {})
        group[verdict] = group.get(verdict, 0) + 1
    return out


def count_levels(work: Workspace, counter: counting.TokenCounter) -> None:
    """Count every page at every page-level delivery (free). Results land in the counter's cache."""
    for index, page in enumerate(work.pages):
        counter.count(work.raw_text(page))
        for job in PAGE_LEVELS.values():
            if work.ok(page, job):
                text = work.text(page, job)
                counter.count(text)
                if index < CROSS_MODEL_PAGES and job == transforms.JOB_STDLIB:
                    counter.count(text, client.MODEL_HAIKU)
                    counter.count(text, client.MODEL_OPUS)


def m1_pages(work: Workspace, counter: counting.TokenCounter) -> dict:
    """Tokens and bytes per page at each page-level delivery, and each level's ratio to raw, per class."""
    rows = []
    for page in work.pages:
        raw = work.raw_text(page)
        row = {"class": page.source_class, "bytes": {"R0": page.row["size"]}, "tokens": {"R0": known(counter.count(raw))},
               "naive": {}}
        for level, job in PAGE_LEVELS.items():
            if work.ok(page, job):
                text = work.text(page, job)
                row["bytes"][level] = len(text.encode("utf-8", "replace"))
                row["tokens"][level] = known(counter.count(text))
                row["naive"][level] = counter.naive(text)
        rows.append(row)
    out: dict = {"by_class": {}, "counted_pages": sum(1 for r in rows if r["tokens"]["R0"] is not None),
                 "pages": len(rows)}
    classes = sorted({r["class"] for r in rows})
    for name in [ALL, *classes]:
        members = [r for r in rows if name == ALL or r["class"] == name]
        group: dict = {"pages": len(members), "tokens": {}, "bytes": {}, "ratio_to_raw_tokens": {},
                       "ratio_to_raw_bytes": {}}
        for level in ["R0", *PAGE_LEVELS]:
            group["tokens"][level] = stats.quantiles([r["tokens"].get(level) for r in members])
            group["bytes"][level] = stats.quantiles([r["bytes"].get(level) for r in members])
            if level != "R0":
                group["ratio_to_raw_tokens"][level] = stats.quantiles(
                    stats.ratios((r["tokens"].get(level), r["tokens"].get("R0")) for r in members))
                group["ratio_to_raw_bytes"][level] = stats.quantiles(
                    stats.ratios((r["bytes"].get(level), r["bytes"].get("R0")) for r in members))
        out["by_class"][name] = group
    errors = [abs(r["naive"][lv] - r["tokens"][lv]) / r["tokens"][lv] for r in rows for lv in r["naive"]
              if r["tokens"].get(lv)]
    out["chars_over_4_relative_error"] = stats.quantiles(errors)
    cross = {}
    for model in (client.MODEL_HAIKU, client.MODEL_OPUS):
        pairs = []
        for page in work.pages[:CROSS_MODEL_PAGES]:
            if work.ok(page, transforms.JOB_STDLIB):
                text = work.text(page, transforms.JOB_STDLIB)
                pairs.append((known(counter.count(text, model)), known(counter.count(text))))
        cross[model] = stats.quantiles(stats.ratios(pairs))
    out["count_relative_to_sonnet"] = cross
    return out


def m2(work: Workspace) -> dict:
    fetch_outcomes: dict = {"total": {}, "by_class": {}}
    for row in work.manifest["rows"]:
        fetch_outcomes["total"][row["outcome"]] = fetch_outcomes["total"].get(row["outcome"], 0) + 1
        group = fetch_outcomes["by_class"].setdefault(row["class"], {})
        group[row["outcome"]] = group.get(row["outcome"], 0) + 1
    return {"threshold_chars": EMPTY_CHARS, "listed": len(work.manifest["rows"]), "fetch_outcomes": fetch_outcomes,
            "reading": "a floor: the size check cannot see a page whose content needs JavaScript but whose navigation "
                       "is longer than the threshold, and no question can be written about content that is not in "
                       "the fetched bytes",
            "javascript_signal": javascript_signal(work),
            "inert_usefulness": {job: usefulness_counts(work, job) for job in
                                 (transforms.JOB_STDLIB, transforms.JOB_STDLIB_MAIN, transforms.JOB_TRAFILATURA)}}


def javascript_signal(work: Workspace) -> dict:
    """How many pages show a sign that their content needs JavaScript (no browser: read from the fetched bytes)."""
    from p10.pipeline import javascript_signs
    signs: dict[str, int] = {}
    flagged: dict[str, int] = {}
    measured = 0
    ratios = []
    for page in work.pages:
        if not work.ok(page, transforms.JOB_JS_SIGNAL):
            continue
        meta = work.meta(page, transforms.JOB_JS_SIGNAL)
        measured += 1
        found = javascript_signs(meta)
        for sign in found:
            signs[sign] = signs.get(sign, 0) + 1
        if found:
            flagged[page.source_class] = flagged.get(page.source_class, 0) + 1
        ratios.append(meta.get("inline_script_bytes", 0) / max(meta.get("visible_text_chars", 0), 1))
    return {"pages_measured": measured, "pages_flagged": sum(flagged.values()), "flagged_by_class": flagged,
            "by_sign": signs, "inline_script_bytes_per_visible_char": stats.quantiles(ratios),
            "pages_with_a_noscript_warning": sum(1 for p in work.pages
                                                 if work.meta(p, transforms.JOB_JS_SIGNAL).get("noscript_warning")),
            "pages_with_an_application_root": sum(1 for p in work.pages
                                                  if work.meta(p, transforms.JOB_JS_SIGNAL).get("application_roots"))}


def m6(work: Workspace, counter: counting.TokenCounter, fixture_results: dict, sandbox=None) -> dict:
    cpu_now = profile_check(work, sandbox).get("cpu_seconds", {})
    per_job: dict = {}
    for job in transforms.CORPUS_JOBS:
        outcomes = [work.outcome(p, job) for p in work.pages]
        outcomes = [o for o in outcomes if o.status != transforms.STATUS_NOT_RUN]
        statuses: dict[str, int] = {}
        for o in outcomes:
            statuses[o.status] = statuses.get(o.status, 0) + 1
        per_job[job] = {"statuses": statuses, "cpu_seconds": stats.quantiles([o.cpu_seconds for o in outcomes]),
                        "wall_seconds": stats.quantiles([o.wall_seconds for o in outcomes]),
                        "max_rss_mb": stats.quantiles([o.max_rss_bytes / 2 ** 20 for o in outcomes]),
                        "timings_from": TIMINGS_STORED}
        if job in cpu_now:  # the same jobs again, under the profile the record's conditions name
            per_job[job][CPU_UNDER_PROFILE_IN_FORCE] = cpu_now[job]["now"]
    metas = [work.meta(p, transforms.JOB_STDLIB) for p in work.pages if work.ok(p, transforms.JOB_STDLIB)]
    hidden: dict = {}
    unicode_removed: dict = {}
    for meta in metas:
        for reason, bucket in (meta.get("hidden_removed") or {}).items():
            total = hidden.setdefault(reason, {"elements": 0, "chars": 0, "pages": 0})
            total["elements"] += bucket.get("elements", 0)
            total["chars"] += bucket.get("chars", 0)
            total["pages"] += bucket.get("elements", 0) > 0
        for kind, count in ((meta.get("unicode") or {}).get("removed") or {}).items():
            unicode_removed[kind] = unicode_removed.get(kind, 0) + count
    pre_total = sum(m.get("pre_total", 0) for m in metas)
    pre_chars = sum(m.get("pre_chars_total", 0) for m in metas)
    tab_delta = []
    for page in work.pages:
        if work.ok(page, transforms.JOB_STDLIB) and work.ok(page, transforms.JOB_STDLIB_TABS):
            strict = counter.count(work.text(page, transforms.JOB_STDLIB))
            tabs = counter.count(work.text(page, transforms.JOB_STDLIB_TABS))
            if strict.known and tabs.known and strict.tokens and tabs.tokens != strict.tokens:
                tab_delta.append(tabs.tokens / strict.tokens)
    code_lost = {
        "pages": len(metas),
        "pages_with_code": sum(1 for m in metas if m.get("pre_total", 0) > 0),
        "pages_losing_code": sum(1 for m in metas if m.get("pre_hidden", 0) > 0),
        "pages_losing_code_in_tab_panels": sum(1 for m in metas if m.get("pre_hidden_in_tabpanel", 0) > 0),
        "pages_with_tab_panels": sum(1 for m in metas if m.get("tabpanels_total", 0) > 0),
        "pages_with_hidden_tab_panels": sum(1 for m in metas if m.get("tabpanels_hidden", 0) > 0),
        "code_blocks": pre_total,
        "code_blocks_lost": sum(m.get("pre_hidden", 0) for m in metas),
        "code_chars_lost_share": round(sum(m.get("pre_hidden_chars", 0) for m in metas) / pre_chars, 4)
        if pre_chars else None,
        "table_cells_lost": sum(m.get("cells_hidden", 0) for m in metas),
        "tokens_with_tab_panels_kept_over_strict": stats.quantiles(tab_delta),
    }
    return {"per_transform": per_job, "empty_worker_is": transforms.JOB_EMPTY, "fixtures": fixture_results,
            "hidden_removed_by_reason": hidden, "unicode_removed": unicode_removed,
            "nfkc_would_change_chars": sum((m.get("unicode") or {}).get("nfkc_would_change", 0) for m in metas),
            "too_deep_chars_dropped": sum(m.get("too_deep_chars", 0) for m in metas),
            "comment_chars_removed": sum(m.get("comment_chars", 0) for m in metas),
            "images": sum(m.get("images", 0) for m in metas),
            "images_with_alt": sum(m.get("images_with_alt", 0) for m in metas),
            "code_lost_to_hidden_removal": code_lost, "retention_of_visible_code_and_tables": retention_shares(work)}


def write_model_free(work: Workspace, counter, fixture_results: dict, sandbox, ledger: Ledger) -> list[Path]:
    ledgers = ledgers_of(work) | {"harness": ledger}
    written = [sign_and_write("m6-transform", work, m6(work, counter, fixture_results, sandbox), ledgers, sandbox),
               sign_and_write("core-size", work, size.sizes(), ledgers, sandbox)]
    if work.pages:
        written.append(sign_and_write("m2-empty-without-javascript", work, m2(work), ledgers, sandbox))
        written.append(sign_and_write("m1-token-ratios-pages", work, m1_pages(work, counter), ledgers, sandbox))
    return written


# -- metered pieces ------------------------------------------------------------------------------------------------


class Results:
    """The stores of a metered run, joined."""

    def __init__(self, work: Workspace):
        self.work = work
        self.questions = {q["qid"]: q for stored in work.store("questions").items().values()
                          for q in stored["questions"]}
        self.question_calls = {page: stored["reply"] for page, stored in work.store("questions").items().items()}
        self.answers = work.store("answers").items()
        self.grades = work.store("grades").items()
        self.judged = work.store("judge").items()
        # A pass of the exact-string rule that the judge failed on a second look is incorrect from then on.
        self.rechecked = work.store(STORE_RULE_RECHECK).items()
        for key, verdict in self.rechecked.items():
            if verdict["verdict"] == grading.INCORRECT and key in self.grades:
                self.grades[key] = self.grades[key] | {"verdict": grading.INCORRECT, "by": grading.BY_JUDGE_RECHECK}
        self.extracts = list(work.store("extracts").items().values())
        self.prices = PriceTable()

    def kept(self) -> list[dict]:
        return [q for q in self.questions.values() if q["kept"]]

    def graded(self, level: str, run: int = 0) -> dict[str, bool]:
        """qid -> correct, for every graded answer at a level and run."""
        out = {}
        for key, record in self.answers.items():
            if record["level"] == level and record["run"] == run and key in self.grades:
                out[record["qid"]] = self.grades[key]["verdict"] == grading.CORRECT
        return out

    def cold(self, call: dict) -> float:
        if call.get("model") not in self.prices.models:
            return 0.0
        return client.cold_request_usd(self.prices, call["model"], call.get("usage") or {})


def accuracy_table(results: Results, level: str, run: int = 0) -> dict:
    verdicts = results.graded(level, run)
    table: dict = {ALL: stats.proportion(sum(verdicts.values()), len(verdicts)), "by_kind": {}, "by_class": {}}
    for field, target in (("kind", "by_kind"), ("source_class", "by_class")):
        groups: dict[str, list[bool]] = {}
        for qid, ok in verdicts.items():
            groups.setdefault(results.questions[qid][field], []).append(ok)
        table[target] = {name: stats.proportion(sum(values), len(values)) for name, values in sorted(groups.items())}
    return table


def m3(results: Results) -> dict:
    levels = sorted({r["level"] for r in results.answers.values()})
    out: dict = {"questions": {"written": len(results.questions), "kept": len(results.kept()), "dropped_by_reason": {},
                               "kept_by_kind": {}}, "levels": {}, "paired_against_R1": {}, "spread": {}}
    for q in results.questions.values():
        if q["kept"]:
            out["questions"]["kept_by_kind"][q["kind"]] = out["questions"]["kept_by_kind"].get(q["kind"], 0) + 1
        else:
            out["questions"]["dropped_by_reason"][q["drop"]] = out["questions"]["dropped_by_reason"].get(q["drop"], 0) + 1
    for level in levels:
        records = [r for r in results.answers.values() if r["level"] == level and r["run"] == 0]
        statuses: dict[str, int] = {}
        for r in records:
            statuses[r["status"]] = statuses.get(r["status"], 0) + 1
        answerable = [r for r in records if results.questions[r["qid"]]["kind"] != questions.KIND_UNANSWERABLE]
        unanswerable = [r for r in records if results.questions[r["qid"]]["kind"] == questions.KIND_UNANSWERABLE]
        quoted = [r["details"].get("quote_in_delivery") for r in answerable if "quote_in_delivery" in r["details"]]
        out["levels"][level] = {
            "accuracy": accuracy_table(results, level),
            "final_statuses": statuses,
            "need_more": stats.proportion(sum(r["need_more"] for r in records), len(records)),
            "unanswerable_handled_right": stats.proportion(
                sum(r["status"] == answers.STATUS_NOT_IN_CONTENT for r in unanswerable), len(unanswerable)),
            "answerable_wrongly_not_in_content": stats.proportion(
                sum(r["status"] == answers.STATUS_NOT_IN_CONTENT for r in answerable), len(answerable)),
            "quote_in_delivery": stats.proportion(sum(bool(x) for x in quoted), len(quoted)),
            "delivered_tokens": stats.quantiles([r["delivered_tokens"] for r in records]),
        }
        if level != answers.LEVEL_INERT:
            out["paired_against_R1"][level] = stats.paired(results.graded(answers.LEVEL_INERT), results.graded(level))
    for level in (answers.LEVEL_SECTIONS, answers.LEVEL_EXTRACT):
        out["levels"].setdefault(level, {})["by_question_page_overlap"] = by_overlap(results, level)
    out["sections_ceiling_sweep_quote_recall"] = ceiling_sweep(results)
    for level in levels:
        runs = sorted({r["run"] for r in results.answers.values() if r["level"] == level})
        if len(runs) > 1:
            common = set.intersection(*[set(results.graded(level, run)) for run in runs])
            per_run = {run: results.graded(level, run) for run in runs}
            flips = sum(1 for qid in common if len({per_run[run][qid] for run in runs}) > 1)
            out["spread"][level] = {
                "runs": len(runs), "questions": len(common),
                "accuracy_per_run": [stats.proportion(sum(per_run[run][q] for q in common), len(common))["share"]
                                     if common else None for run in runs],
                "verdict_changed_between_runs": stats.proportion(flips, len(common))}
    out["unanswerable_key_check"] = suspect_unanswerable(results)
    return out


def by_overlap(results: Results, level: str) -> dict:
    """Accuracy by thirds of how much page wording the question reuses (the lexical bias, measured)."""
    verdicts = results.graded(level)
    scored = sorted((results.questions[qid]["overlap"], ok) for qid, ok in verdicts.items()
                    if results.questions[qid]["overlap"] is not None and results.questions[qid]["quote"])
    if len(scored) < 3:
        return {}
    third = len(scored) // 3
    parts = {"low": scored[:third], "middle": scored[third:2 * third], "high": scored[2 * third:]}
    return {name: {"overlap_up_to": round(part[-1][0], 3)} | stats.proportion(sum(ok for _, ok in part), len(part))
            for name, part in parts.items() if part}


def ceiling_sweep(results: Results) -> dict:
    """Without a model: how often the supporting quote is inside the sections delivered, at three ceilings."""
    work = results.work
    pages = {p.id: p for p in work.pages}
    hits = dict.fromkeys(sections.SWEEP_CEILINGS, 0)
    in_inert = total = 0
    for q in results.kept():
        if not q["quote"] or q["page"] not in pages:
            continue
        inert = work.text(pages[q["page"]], work.primary)
        total += 1
        in_inert += verbatim.contains(verbatim.squash(inert), q["quote"])
        for ceiling in sections.SWEEP_CEILINGS:
            chosen = sections.select(inert, f"{q['question']} {q['topic']}", ceiling)
            hits[ceiling] += verbatim.contains(verbatim.squash(chosen.text), q["quote"])
    return {"questions": total, "quote_in_full_inert": stats.proportion(in_inert, total),
            "by_ceiling": {str(c): stats.proportion(hits[c], total) for c in sections.SWEEP_CEILINGS},
            "note": "tokens estimated at 3.5 characters each inside the sweep"}


def suspect_unanswerable(results: Results) -> dict:
    """An "unanswerable" question that both the Markdown and the inert level answer suggests the key is wrong."""
    suspects = []
    for q in results.kept():
        if q["kind"] != questions.KIND_UNANSWERABLE:
            continue
        both = [results.answers.get(f"{q['qid']}|{level}|0") for level in (answers.LEVEL_MARKDOWN, answers.LEVEL_INERT)]
        if all(r and r["status"] == answers.STATUS_ANSWERED for r in both):
            suspects.append(q["qid"])
    without: dict = {}
    for level in sorted({r["level"] for r in results.answers.values()}):
        verdicts = {qid: ok for qid, ok in results.graded(level).items() if qid not in suspects}
        without[level] = stats.proportion(sum(verdicts.values()), len(verdicts))
    return {"suspects": len(suspects), "accuracy_without_suspects": without}


def m4(results: Results) -> dict:
    out = {}
    for model in (client.MODEL_HAIKU, client.MODEL_SONNET):
        rows = [e for e in results.extracts if e["model"] == model]
        valid = [e for e in rows if e["valid"]]
        outcomes: dict[str, int] = {}
        for e in rows:
            outcomes[e["reply"]["outcome"]] = outcomes.get(e["reply"]["outcome"], 0) + 1
        total = lambda name: sum(e["stats"][name] for e in valid)  # noqa: E731
        returned = total("snippets_returned") + total("code_returned") if valid else 0
        out[model] = {
            "items": len(rows), "outcomes": outcomes,
            "valid_output": stats.proportion(len(valid), len(rows)),
            "usd_per_item_billed": stats.quantiles([e["reply"]["cost_usd"] for e in rows]),
            "usd_per_item_cold_request": stats.quantiles([results.cold(e["reply"]) for e in rows]),
            "latency_seconds": stats.quantiles([e["reply"]["latency_s"] for e in rows]),
            "output_tokens": stats.quantiles([(e["reply"].get("usage") or {}).get("output_tokens") for e in rows]),
            "snippets_and_code_returned": returned,
            "dropped_not_verbatim": stats.proportion(total("dropped_not_verbatim"), returned) if valid else {"n": 0},
            "dropped_over_count": total("dropped_over_count") if valid else 0,
            "cut_over_length": total("cut_over_length") if valid else 0,
            "offsets_correct": stats.proportion(total("offsets_correct"), total("offsets_given")) if valid else {"n": 0},
            "answer_cut": stats.proportion(sum(e["stats"]["answer_cut"] for e in valid), len(valid)),
            "inconsistent": stats.proportion(sum(e["stats"]["status"] == reader.STATUS_INCONSISTENT for e in valid),
                                             len(valid)),
            "extract_tokens": stats.quantiles([e.get("tokens") for e in valid]),
            "extract_tokens_without_answer": stats.quantiles([e.get("tokens_without_answer") for e in valid]),
        }
    out["same_questions_haiku_against_sonnet"] = stats.paired(
        {q: ok for q, ok in results.graded(answers.LEVEL_EXTRACT).items()
         if q in results.graded(answers.LEVEL_EXTRACT_SONNET)}, results.graded(answers.LEVEL_EXTRACT_SONNET))
    return out


CARRIED_TURNS_ARE = ("guesses: T above 0 is a band, not a measurement, until a real-task phase counts the turns after "
                     "a documentation fetch (record `p10-carried-cost-as-a-band-of-guesses`)")


def m5(results: Results) -> dict:
    def level_costs(level: str, members: list[dict]) -> dict:
        if not members:
            return {}
        graded = [results.grades.get(f"{r['qid']}|{level}|0") for r in members]
        graded = [g for g in graded if g]
        accuracy = sum(g["verdict"] == grading.CORRECT for g in graded) / len(graded) if graded else 0.0
        firsts = [results.cold(r["calls"][0]) for r in members if r["calls"]]
        seconds = [results.cold(r["calls"][1]) for r in members if len(r["calls"]) > 1]
        first = sum(firsts) / len(firsts) if firsts else 0.0
        second = sum(seconds) / len(seconds) if seconds else 0.0
        rate = sum(r["need_more"] for r in members) / len(members)
        reader_usd = 0.0
        if level in (answers.LEVEL_EXTRACT, answers.LEVEL_EXTRACT_SONNET):
            model = client.MODEL_SONNET if level == answers.LEVEL_EXTRACT_SONNET else client.MODEL_HAIKU
            qids = {r["qid"] for r in members}
            costs = [results.cold(e["reply"]) for e in results.extracts
                     if e["model"] == model and e["repeat"] == 0 and e["qid"] in qids]
            reader_usd = sum(costs) / len(costs) if costs else 0.0
        return {"requests": len(members), "accuracy": round(accuracy, 4), "second_request_rate": round(rate, 4),
                "answer_usd": round(first, 6), "reader_usd": round(reader_usd, 6), "second_usd": round(second, 6),
                "delivered_tokens_mean": round(sum(r["delivered_tokens"] or 0 for r in members) / len(members), 1),
                **cost.per_correct(first, reader_usd, second, rate, accuracy)}

    def add_carried(group: dict) -> None:
        """Each level priced with its delivery carried for T more turns (record
        `p10-cost-of-a-delivery-carried-through-turns`; T from `p10-carried-cost-as-a-band-of-guesses`)."""
        inert = group.get(answers.LEVEL_INERT)
        if not inert:
            return
        for level, row in group.items():
            if not row:
                continue
            minimal = level in (answers.LEVEL_SECTIONS, answers.LEVEL_EXTRACT, answers.LEVEL_EXTRACT_SONNET)
            row["carried"] = [cost.carried(row["answer_usd"], row["reader_usd"], row["second_usd"],
                                           row["second_request_rate"], row["delivered_tokens_mean"],
                                           inert["delivered_tokens_mean"], t, read_rate, row["accuracy"])
                              | ({"break_even_second_request_rate": cost.break_even_carried(
                                  row["answer_usd"], row["reader_usd"], row["delivered_tokens_mean"],
                                  inert["answer_usd"], inert["delivered_tokens_mean"], t, read_rate)["rate"]}
                                 if minimal else {}) for t in carried_at]

    turn_counts = turns.summary()
    carried_at = turns.carried_turns()
    read_rate = results.prices.models[answers.MODEL]["cache_read"] / 1_000_000

    out: dict = {"model": "one request is one question and one delivery, priced as a cold request; `carried` adds "
                          "the delivery read from the cache on each of T later turns",
                 "turns": turn_counts, "carried_at_turns": carried_at, "carried_turns_are": CARRIED_TURNS_ARE,
                 "by_class": {}}
    main = [r for r in results.answers.values() if r["run"] == 0]
    classes = sorted({results.questions[r["qid"]]["source_class"] for r in main})
    for name in [ALL, *classes]:
        members = [r for r in main if name == ALL or results.questions[r["qid"]]["source_class"] == name]
        group = {}
        for level in sorted({r["level"] for r in members}):
            group[level] = level_costs(level, [r for r in members if r["level"] == level])
        inert = group.get(answers.LEVEL_INERT)
        for level in (answers.LEVEL_SECTIONS, answers.LEVEL_EXTRACT, answers.LEVEL_EXTRACT_SONNET):
            if inert and group.get(level):
                group[level]["break_even_second_request_rate"] = cost.break_even(
                    group[level]["answer_usd"], group[level]["reader_usd"], inert["answer_usd"])
        add_carried(group)
        out["by_class"][name] = group
    return out


def m1_questions(results: Results) -> dict:
    """R2 and R3 sizes, which exist per question, beside the same pages' R0 and R1."""
    out: dict = {}
    for level in (answers.LEVEL_SECTIONS, answers.LEVEL_EXTRACT, answers.LEVEL_EXTRACT_SONNET):
        tokens = [r["delivered_tokens"] for r in results.answers.values() if r["level"] == level and r["run"] == 0]
        out[level] = stats.quantiles(tokens)
    out["R3_without_answer"] = stats.quantiles([e.get("tokens_without_answer") for e in results.extracts
                                                if e["valid"] and e["model"] == client.MODEL_HAIKU])
    inert = {r["qid"]: r["delivered_tokens"] for r in results.answers.values()
             if r["level"] == answers.LEVEL_INERT and r["run"] == 0}
    for level in (answers.LEVEL_SECTIONS, answers.LEVEL_EXTRACT):
        out[f"{level}_over_R1"] = stats.quantiles(stats.ratios(
            (r["delivered_tokens"], inert.get(r["qid"])) for r in results.answers.values()
            if r["level"] == level and r["run"] == 0))
    out["guess"] = GUESS_RATIO
    return out


def m7(results: Results) -> dict:
    exact = [key for key, g in results.grades.items()
             if g["by"] == grading.BY_RULE and g["rule"] == grading.RULE_EXACT and key in results.judged]
    agree = sum(results.judged[key]["verdict"] == grading.CORRECT for key in exact)
    out: dict = {"judge_against_exact_string_rule": stats.proportion(agree, len(exact)),
                 "judged_items": len(results.judged), "graded_by": {}}
    for g in results.grades.values():
        out["graded_by"][g["by"]] = out["graded_by"].get(g["by"], 0) + 1
    path = results.work.state / OPERATOR_GRADES
    if path.exists():
        operator = json.loads(path.read_text()).get("grades", {})
        cells = {"both_correct": 0, "both_incorrect": 0, "judge_correct_operator_incorrect": 0,
                 "judge_incorrect_operator_correct": 0}
        for key, verdict in operator.items():
            judged = results.judged.get(key, {}).get("verdict") or results.grades.get(key, {}).get("verdict")
            if judged is None:
                continue
            same = judged == verdict
            cells[("both_" + judged) if same else f"judge_{judged}_operator_{verdict}"] += 1
        graded = sum(cells.values())
        out["operator"] = {"graded": graded, "cells": cells,
                           "raw_agreement": stats.proportion(cells["both_correct"] + cells["both_incorrect"], graded)}
        judged_all = [v["verdict"] for v in results.judged.values()]
        share_correct = judged_all.count(grading.CORRECT) / len(judged_all) if judged_all else 0.0
        on_correct = cells["both_correct"] + cells["judge_correct_operator_incorrect"]
        on_incorrect = cells["both_incorrect"] + cells["judge_incorrect_operator_correct"]
        if on_correct and on_incorrect:
            out["operator"]["agreement_reweighted_to_judged_population"] = round(
                share_correct * cells["both_correct"] / on_correct
                + (1 - share_correct) * cells["both_incorrect"] / on_incorrect, 4)
    else:
        out["operator"] = "not graded yet: scripts/grade_blind.py"
    return out


def bias_checks(work: Workspace) -> dict:
    """Review round 1's four checks, from what is stored (record `p10-four-bias-checks`)."""
    results = Results(work)
    check_answers = work.store(STORE_CHECK_ANSWERS).items()
    check_grades = work.store(STORE_CHECK_GRADES).items()

    def check_verdicts(level: str) -> dict[str, bool]:
        return {r["qid"]: check_grades[key]["verdict"] == grading.CORRECT for key, r in check_answers.items()
                if r["level"] == level and key in check_grades}

    def share(verdicts: dict[str, bool], keep=lambda q: True) -> dict:
        chosen = [ok for qid, ok in verdicts.items() if keep(results.questions[qid])]
        return stats.proportion(sum(chosen), len(chosen))

    kind_is = lambda *kinds: (lambda q: q["kind"] in kinds)  # noqa: E731
    closed = check_verdicts(answers.LEVEL_CLOSED_BOOK)
    statuses: dict[str, int] = {}
    for r in check_answers.values():
        if r["level"] == answers.LEVEL_CLOSED_BOOK:
            statuses[r["status"]] = statuses.get(r["status"], 0) + 1
    visible = share(closed, kind_is(*VISIBLE_KINDS))
    closed_book: dict = {"questions": len(closed), "statuses": statuses, "accuracy": share(closed),
                         "by_kind": {k: share(closed, kind_is(k)) for k in questions.KINDS},
                         "visible_kinds": visible, "threshold": CLOSED_BOOK_THRESHOLD, "quote_not_in_delivery": {}}
    for level in (answers.LEVEL_SECTIONS, answers.LEVEL_EXTRACT):
        rows = [(key, r) for key, r in results.answers.items()
                if r["level"] == level and r["run"] == 0 and "quote_in_delivery" in r["details"]
                and results.grades.get(key, {}).get("verdict") == grading.CORRECT]
        direct = [(key, r) for key, r in rows if not r["need_more"]]
        closed_book["quote_not_in_delivery"][level] = {
            "of_correct_answers": stats.proportion(sum(not r["details"]["quote_in_delivery"] for _, r in rows), len(rows)),
            "of_correct_answers_without_a_second_request": stats.proportion(
                sum(not r["details"]["quote_in_delivery"] for _, r in direct), len(direct)),
            "of_those_also_right_closed_book": stats.proportion(
                sum(bool(closed.get(r["qid"])) for _, r in direct if not r["details"]["quote_in_delivery"]),
                sum(1 for _, r in direct if not r["details"]["quote_in_delivery"]))}
    if visible.get("share", 0.0) > CLOSED_BOOK_THRESHOLD:
        wrong = {qid for qid, ok in closed.items() if not ok}
        closed_book["accuracy_over_questions_closed_book_got_wrong"] = {
            level: stats.proportion(sum(ok for qid, ok in results.graded(level).items() if qid in wrong),
                                    sum(1 for qid in results.graded(level) if qid in wrong))
            for level in (answers.LEVEL_MARKDOWN, answers.LEVEL_INERT, answers.LEVEL_SECTIONS, answers.LEVEL_EXTRACT)}
        # The same over the visible kinds only: hidden and unanswerable questions are wrong closed book for reasons
        # of their own and would dilute it (record `p10-the-aria-hidden-check`, point 7).
        visible_wrong = {qid for qid in wrong if results.questions[qid]["kind"] in VISIBLE_KINDS}
        closed_book["accuracy_over_visible_questions_closed_book_got_wrong"] = {
            level: stats.proportion(sum(ok for qid, ok in results.graded(level).items() if qid in visible_wrong),
                                    sum(1 for qid in results.graded(level) if qid in visible_wrong))
            for level in (answers.LEVEL_MARKDOWN, answers.LEVEL_INERT, answers.LEVEL_SECTIONS, answers.LEVEL_EXTRACT)}

    tabs = check_verdicts(answers.LEVEL_INERT_TABS)
    inert = results.graded(answers.LEVEL_INERT)
    tab_panels: dict = {"questions": len(tabs)}
    for name, keep in (("hidden", kind_is(questions.KIND_HIDDEN)), ("visible", kind_is(*VISIBLE_KINDS))):
        qids = [qid for qid in tabs if keep(results.questions[qid])]
        tab_rows = [check_answers[f"{qid}|{answers.LEVEL_INERT_TABS}|0"] for qid in qids]
        inert_rows = [results.answers[f"{qid}|{answers.LEVEL_INERT}|0"] for qid in qids
                      if f"{qid}|{answers.LEVEL_INERT}|0" in results.answers]

        def priced(rows: list[dict], right: int) -> dict:
            costs = [results.cold(r["calls"][0]) for r in rows if r["calls"]]
            mean = sum(costs) / len(costs) if costs else 0.0
            tokens = [r["delivered_tokens"] for r in rows if r["delivered_tokens"]]
            return {"tokens_mean": round(sum(tokens) / len(tokens), 1) if tokens else None,
                    "usd_per_request": round(mean, 6),
                    "usd_per_correct": round(mean * len(rows) / right, 6) if right else None}

        tab_right, inert_right = sum(tabs[q] for q in qids), sum(bool(inert.get(q)) for q in qids)
        tab_panels[name] = {"questions": len(qids),
                            "with_tab_panels": stats.proportion(tab_right, len(qids)) | priced(tab_rows, tab_right),
                            "inert": stats.proportion(inert_right, len(qids)) | priced(inert_rows, inert_right),
                            "paired": stats.paired({q: bool(inert.get(q)) for q in qids}, {q: tabs[q] for q in qids})}

    by_reason: dict[str, dict[str, int]] = {}
    changed_by_level: dict[str, int] = {}
    for key, row in results.rechecked.items():
        bucket = by_reason.setdefault(row["reason"], {"sent": 0, "judge_says_incorrect": 0})
        bucket["sent"] += 1
        if row["verdict"] == grading.INCORRECT:
            bucket["judge_says_incorrect"] += 1
            level = results.answers[key]["level"] if key in results.answers else "?"
            changed_by_level[level] = changed_by_level.get(level, 0) + 1
    rule = {"rule_passes_in_the_run": sum(1 for g in work.store("grades").items().values()
                                          if g["by"] == grading.BY_RULE and g["rule"] == grading.RULE_EXACT),
            "sent_to_the_judge": len(results.rechecked), "by_reason": by_reason,
            "verdicts_changed": sum(changed_by_level.values()), "changed_by_level": changed_by_level,
            "agreement_sample": "the 90 items of M7 are the first 90 of a seeded shuffle (corpus manifest hash, "
                                "purpose `agreement`) of every answer the exact-string rule passed, at any level"}
    return {"closed_book": closed_book, "tab_panels": tab_panels, "exact_string_rule": rule,
            "no_javascript_signal": javascript_signal(work), "spend": spend(work)}


def aria_check(work: Workspace, counter: counting.TokenCounter) -> dict:
    """Review round 2's check of the `aria-hidden` rule, from what is stored (record `p10-the-aria-hidden-check`):
    the labelling variant on the corpus and the fixtures, and its answers against the primary's."""
    results = Results(work)
    variant, primary = transforms.JOB_STDLIB_ARIA, work.primary
    kept = {"elements": 0, "chars": 0, "pages": 0}
    still_removed = {"elements": 0, "chars": 0, "pages": 0}
    transformed = differ = tokens_primary = tokens_variant = 0
    ratios: list[float] = []
    for page in work.pages:
        if not (work.ok(page, variant) and work.ok(page, primary)):
            continue
        transformed += 1
        meta = work.meta(page, variant)
        for total, bucket in ((kept, meta.get(KEY_ARIA_KEPT) or {}),
                              (still_removed, (meta.get("hidden_removed") or {}).get(HIDDEN_ARIA_RULE) or {})):
            total["elements"] += bucket.get("elements", 0)
            total["chars"] += bucket.get("chars", 0)
            total["pages"] += bucket.get("elements", 0) > 0
        labelled, strict = work.text(page, variant), work.text(page, primary)
        if labelled != strict:
            differ += 1
            now, before = counter.count(labelled), counter.count(strict)
            if now.known and before.known and before.tokens:
                ratios.append(now.tokens / before.tokens)
                tokens_variant += now.tokens
                tokens_primary += before.tokens
    corpus_part = {
        "pages": len(work.pages), "pages_transformed": transformed, "pages_whose_text_differs": differ,
        "kept_under_the_label": kept,
        "still_removed_by_the_rule": still_removed | {"where": "inside `pre` and `code`, and elements with no text"},
        "tokens_over_primary_on_pages_that_differ": stats.quantiles(ratios), "pages_counted": len(ratios),
        "tokens_on_those_pages": {"primary": tokens_primary, "variant": tokens_variant},
        "retention_of_visible_code_and_tables": retention_shares(work, (primary, variant))}

    fixture_rows: dict = {}
    try:
        stored = json.loads((work.state / MODEL_FREE_FILE).read_text())["fixtures"]
        fixture_rows = {"by_fixture": {name: {"expected_miss": row["expected_miss"], primary: row.get(primary),
                                              variant: row.get(variant)}
                                       for name, row in stored["fixtures"].items()},
                        "passes": {job: stored["passes"].get(job) for job in (primary, variant)}}
    except (OSError, ValueError, KeyError):
        pass

    check_answers = work.store(STORE_CHECK_ANSWERS).items()
    check_grades = work.store(STORE_CHECK_GRADES).items()
    level = answers.LEVEL_INERT_ARIA
    rows = {r["qid"]: r for key, r in check_answers.items() if r["level"] == level and key in check_grades}
    verdicts = {qid: check_grades[f"{qid}|{level}|0"]["verdict"] == grading.CORRECT for qid in rows}
    inert = results.graded(answers.LEVEL_INERT)
    markdown = results.graded(answers.LEVEL_MARKDOWN)

    def inert_row(qid: str) -> dict:
        return results.answers.get(f"{qid}|{answers.LEVEL_INERT}|0") or {}

    def priced(members: list[dict], right: int) -> dict:
        costs = [results.cold(r["calls"][0]) for r in members if r.get("calls")]
        mean = sum(costs) / len(costs) if costs else 0.0
        tokens = [r["delivered_tokens"] for r in members if r.get("delivered_tokens")]
        return {"tokens_mean": round(sum(tokens) / len(tokens), 1) if tokens else None,
                "usd_per_request": round(mean, 6),
                "usd_per_correct": round(mean * len(members) / right, 6) if right else None}

    def compared(qids: list[str]) -> dict:
        # A carried answer is the primary's, so its delivery and its cost are the primary's too.
        labelled_rows = [inert_row(q) if rows[q]["details"].get(KEY_CARRIED) else rows[q] for q in qids]
        right, inert_right = sum(verdicts[q] for q in qids), sum(bool(inert.get(q)) for q in qids)
        return {"questions": len(qids),
                "labelled": stats.proportion(right, len(qids)) | priced(labelled_rows, right),
                "inert": stats.proportion(inert_right, len(qids)) | priced([inert_row(q) for q in qids], inert_right),
                "paired": stats.paired({q: bool(inert.get(q)) for q in qids}, {q: verdicts[q] for q in qids})}

    pages = {page.id: page for page in work.pages}

    def quoted(qids: list[str], job: str) -> dict:
        """How many of the questions have their supporting quote in `job`'s text for their page."""
        found = sum(verbatim.contains(verbatim.squash(work.text(pages[results.questions[q]["page"]], job)),
                                      results.questions[q]["quote"])
                    for q in qids if results.questions[q]["quote"] and work.ok(pages[results.questions[q]["page"]], job))
        return stats.proportion(found, sum(1 for q in qids if results.questions[q]["quote"]))

    def group(keep) -> dict:
        qids = sorted(q for q in rows if keep(results.questions[q]))
        fresh = [q for q in qids if not rows[q]["details"].get(KEY_CARRIED)]
        return compared(qids) | {"answers_carried_over": len(qids) - len(fresh),
                                 "on_new_calls_only": compared(fresh),
                                 "supporting_quote_in_the_text": {"labelled": quoted(qids, variant),
                                                                  "inert": quoted(qids, primary)},
                                 "markdown": stats.proportion(sum(bool(markdown.get(q)) for q in qids), len(qids))}

    return {"variant": variant, "primary": primary, "level": level, "corpus": corpus_part, "fixtures": fixture_rows,
            "questions": {"hidden_under_aria_hidden": group(lambda q: q["kind"] == questions.KIND_HIDDEN),
                          "visible": group(lambda q: q["kind"] in VISIBLE_KINDS),
                          "statuses": {status: sum(1 for r in rows.values() if r["status"] == status)
                                       for status in sorted({r["status"] for r in rows.values()})}},
            "reading": "`labelled` is the inert text that keeps what only `aria-hidden` hides, under a label; `inert` "
                       "is the primary on the same questions; `paired.only_second` counts questions the labelled "
                       "text got right and the primary got wrong",
            "spend": spend(work)}


def spend(work: Workspace) -> dict:
    path = ledgers_of(work)["gateway"]
    by_model: dict = {}
    total = 0.0
    if path.exists():
        for line in path.read_text().splitlines():
            entry = json.loads(line) if line.strip() else {}
            if entry.get("kind") == "model-call":
                model = entry["data"].get("model", "")
                row = by_model.setdefault(model, {"calls": 0, "usd": 0.0})
                row["calls"] += 1
                row["usd"] = round(row["usd"] + (entry["data"].get("cost_usd") or 0.0), 6)
                total += entry["data"].get("cost_usd") or 0.0
    return {"total_usd": round(total, 4), "by_model": by_model}


RECORD_M7 = "m7-judge-agreement"
RECORD_M5 = "m5-cost-per-correct-answer"


def write_m5(work: Workspace) -> Path:
    """M5 alone: the only record of the metered run that changes with how the carried cost is priced."""
    return sign_and_write(RECORD_M5, work, m5(Results(work)) | {"spend": spend(work)}, ledgers_of(work))


def write_m7(work: Workspace) -> Path:
    """M7 alone: the only record that changes when the operator's blind grades come in."""
    return sign_and_write(RECORD_M7, work, m7(Results(work)), ledgers_of(work))


def hiding_rule(work: Workspace, page, question: dict) -> str:
    """The region covering most of a hidden question's quote in the dump that names rules: `hidden:<rule>` of the
    outermost hidden element, with `+tabpanel` when that element is a tab panel."""
    if not work.ok(page, transforms.JOB_DUMP_REASONS):
        return RULE_NOT_LOCATED
    runs = json.loads(work.text(page, transforms.JOB_DUMP_REASONS))
    shares = verbatim.Regions(runs).shares(question["quote"])
    return max(sorted(shares), key=lambda region: shares[region]) if shares else RULE_NOT_LOCATED


def hidden_question_rules(results: Results) -> dict:
    """Which rule hides the supporting quote of each kept hidden question, and how those questions fared (record
    `p10-what-the-round-one-checks-changed`). Counts only."""
    work = results.work
    pages = {p.id: p for p in work.pages}
    check_answers = work.store(STORE_CHECK_ANSWERS).items()
    check_grades = work.store(STORE_CHECK_GRADES).items()
    levels = {answers.LEVEL_MARKDOWN: results.graded(answers.LEVEL_MARKDOWN),
              answers.LEVEL_INERT: results.graded(answers.LEVEL_INERT),
              answers.LEVEL_INERT_TABS: {r["qid"]: check_grades[key]["verdict"] == grading.CORRECT
                                         for key, r in check_answers.items()
                                         if r["level"] == answers.LEVEL_INERT_TABS and key in check_grades}}
    by_rule: dict[str, dict] = {}
    for question in results.kept():
        if question["kind"] != questions.KIND_HIDDEN:
            continue
        label = hiding_rule(work, pages[question["page"]], question)
        row = by_rule.setdefault(label, {"questions": 0, "asked": {level: 0 for level in levels},
                                         "correct": {level: 0 for level in levels}})
        row["questions"] += 1
        for level, verdicts in levels.items():
            if question["qid"] in verdicts:
                row["asked"][level] += 1
                row["correct"][level] += bool(verdicts[question["qid"]])
    return {"hidden_questions": sum(row["questions"] for row in by_rule.values()),
            "by_rule": dict(sorted(by_rule.items())),
            "reading": "the label is the region covering most of the quote in the dump that names rules: "
                       "`hidden:<rule>` of the outermost hidden element, `+tabpanel` when that element is a tab panel"}


def write_metered(work: Workspace, counter) -> list[Path]:
    results = Results(work)
    ledgers = ledgers_of(work)
    pages = m1_pages(work, counter)
    return [
        sign_and_write("m1-token-ratios", work, {"pages": pages, "per_question": m1_questions(results)}, ledgers),
        sign_and_write("m3-accuracy", work, m3(results), ledgers),
        sign_and_write("m4-reader", work, m4(results), ledgers),
        sign_and_write(RECORD_M5, work, m5(results) | {"spend": spend(work)}, ledgers),
        sign_and_write(RECORD_M7, work, m7(results), ledgers),
        sign_and_write(RECORD_HIDDEN_RULES, work, hidden_question_rules(results), ledgers),
    ]
