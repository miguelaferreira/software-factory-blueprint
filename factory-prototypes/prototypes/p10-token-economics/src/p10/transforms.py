"""Run the transforms over pages, each in the parser sandbox, and keep what comes back (records
`p10-inert-transforms-and-the-markdown-baseline` and `p10-transform-sandbox-sandbox-exec`).

Z1 never parses a page. It starts one sandboxed worker per (page, job), then reads back a text it treats as untrusted
and a `meta.json` it checks against a shape of counts and short strings.
"""

from __future__ import annotations

import json
import shutil
import sys
from dataclasses import asdict
from pathlib import Path

from adapters.parser_sandbox.interface import STATUS_OK, Limits, Outcome, ParserSandbox
from p10.state import ROOT, p10_state

WORKER = ROOT / "shared" / "transform" / "worker.py"
INTERPRETER_FLAGS = ("-I", "-B")  # isolated; no bytecode written next to code the worker may only read
IMPORT_ROOTS = (ROOT, ROOT / "shared")
READABLE = (ROOT / "adapters", ROOT / "shared" / "transform")
JOB_RAW = "raw"
JOB_MARKDOWN = "markdown-markdownify"
JOB_STDLIB = "inert-stdlib"
JOB_STDLIB_TABS = "inert-stdlib-tabs"
JOB_STDLIB_MAIN = "inert-stdlib-main"
JOB_TRAFILATURA = "inert-trafilatura"
JOB_TRAFILATURA_RAW = "inert-trafilatura-raw"
JOB_DUMP = "text-dump"
JOB_EMPTY = "empty"
JOB_RETENTION = "retention"
JOB_JS_SIGNAL = "js-signal"
INERT_CANDIDATES = (JOB_STDLIB, JOB_TRAFILATURA)  # the two the primary is chosen from
CORPUS_JOBS = (JOB_MARKDOWN, JOB_STDLIB, JOB_STDLIB_TABS, JOB_STDLIB_MAIN, JOB_TRAFILATURA, JOB_DUMP, JOB_EMPTY)
JOB_DUMP_REASONS = "text-dump-reasons"  # the dump, each hidden run labelled with the rule that hides it
SIGNAL_JOBS = (JOB_JS_SIGNAL,)  # no text, only signs read from the page
JOB_STDLIB_ARIA = "inert-stdlib-aria"  # what only `aria-hidden` hides is kept under a label (record `p10-the-aria-hidden-check`)
DETAIL_JOBS = (JOB_DUMP_REASONS, JOB_STDLIB_ARIA)  # run over the corpus, outside the transforms M6 compares
RETENTION_OF = (JOB_MARKDOWN, JOB_STDLIB, JOB_STDLIB_TABS, JOB_STDLIB_MAIN, JOB_TRAFILATURA)
RETENTION_OF_VARIANTS = (JOB_STDLIB_ARIA,)  # measured by the same yardstick, outside the choice of the primary
MAX_TEXT_BYTES = 10 * 1024 * 1024
MAX_META_BYTES = 2 * 1024 * 1024
MAX_META_DEPTH = 4
MAX_META_STRING = 2100
STATUS_OUTPUT_REFUSED = "output-refused"
STATUS_NOT_RUN = "not-run"
# Bumped when a job's output changes, so a finished folder from the older version is run again, not reused.
# Record `p10-labels-page-text-cannot-forge` changed three jobs' text (brackets inside labels, on two pages). The
# main-only job's text changed on no page; it is run again with the others so that one version of the transform
# wrote every stored output.
EPOCHS = {JOB_STDLIB: 4, JOB_STDLIB_TABS: 4, JOB_STDLIB_MAIN: 4, JOB_STDLIB_ARIA: 2, JOB_DUMP: 2, JOB_RETENTION: 3}
KEY_EPOCH = "epoch"
FILE_TEXT = "text"
FILE_META = "meta.json"
FILE_OUTCOME = "outcome.json"


def derived_dir(job: str, sha256: str) -> Path:
    return p10_state() / "derived" / job / sha256


def _meta_ok(value, depth: int = 0) -> bool:
    """Counts, flags, short strings, and shallow maps and lists of those. Nothing else comes back into Z1."""
    if isinstance(value, bool) or value is None or isinstance(value, (int, float)):
        return True
    if isinstance(value, str):
        return len(value) <= MAX_META_STRING
    if depth >= MAX_META_DEPTH:
        return False
    if isinstance(value, dict):
        return all(isinstance(k, str) and len(k) <= 80 and _meta_ok(v, depth + 1) for k, v in value.items())
    if isinstance(value, list):
        return all(_meta_ok(v, depth + 1) for v in value)
    return False


def read_meta(folder: Path) -> dict:
    path = folder / FILE_META
    if not path.exists() or path.stat().st_size > MAX_META_BYTES:
        return {}
    try:
        meta = json.loads(path.read_text())
    except ValueError:
        return {}
    return meta if isinstance(meta, dict) and _meta_ok(meta) else {}


def run_job(sandbox: ParserSandbox, job: str, source: Path, out: Path, *, base_url: str = "", charset: str = "",
            second: Path | None = None, limits: Limits = Limits()) -> Outcome:
    """One sandboxed worker. `out` is emptied first; afterwards it holds `text`, `meta.json` and `outcome.json`."""
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    command = [sys.executable, *INTERPRETER_FLAGS, str(WORKER), ":".join(str(r) for r in IMPORT_ROOTS), job,
               str(source), str(out), base_url, charset]
    readable = [*READABLE, source]
    if second is not None:
        command.append(str(second))
        readable.append(second)
    outcome = sandbox.run(command, readable=readable, output=out, limits=limits, listable=IMPORT_ROOTS)
    text = out / FILE_TEXT
    if outcome.status == STATUS_OK and (not text.exists() or text.stat().st_size > MAX_TEXT_BYTES
                                        or (not read_meta(out) and job != JOB_EMPTY)):
        outcome = Outcome(STATUS_OUTPUT_REFUSED, outcome.returncode, outcome.cpu_seconds, outcome.wall_seconds,
                          outcome.max_rss_bytes)
    (out / FILE_OUTCOME).write_text(json.dumps(asdict(outcome) | {KEY_EPOCH: EPOCHS.get(job, 1)}))
    return outcome


def cached_outcome(folder: Path, job: str = "") -> Outcome:
    """What a finished job left, or an outcome with status `not-run` (also when an older version of `job` left it)."""
    try:
        stored = json.loads((folder / FILE_OUTCOME).read_text())
        if stored.pop(KEY_EPOCH, 1) != EPOCHS.get(job, 1):
            return Outcome(STATUS_NOT_RUN)
        return Outcome(**stored)
    except (OSError, ValueError, TypeError, AttributeError):
        return Outcome(STATUS_NOT_RUN)


def transform_page(sandbox: ParserSandbox, job: str, row: dict, source: Path) -> Outcome:
    """A corpus page through one job, once: a finished folder is reused."""
    folder = derived_dir(job, row["sha256"])
    done = cached_outcome(folder, job)
    if done.status != STATUS_NOT_RUN:
        return done
    return run_job(sandbox, job, source, folder, base_url=row.get("final_url") or row["url"],
                   charset=row.get("charset", ""))


def retention_for(sandbox: ParserSandbox, job: str, row: dict, source: Path) -> dict:
    """How much visible code and table content `job`'s text kept, by the shared yardstick."""
    folder = derived_dir(f"{JOB_RETENTION}-{job}", row["sha256"])
    delivered = derived_dir(job, row["sha256"]) / FILE_TEXT
    if cached_outcome(folder, JOB_RETENTION).status == STATUS_NOT_RUN and delivered.exists():
        run_job(sandbox, JOB_RETENTION, source, folder, charset=row.get("charset", ""), second=delivered)
    return read_meta(folder)


def text_of(job: str, sha256: str) -> str:
    """The delivered text of a page at one level. Untrusted content: callers send it to a model or count it, and
    never print it."""
    return (derived_dir(job, sha256) / FILE_TEXT).read_text(encoding="utf-8", errors="replace")
