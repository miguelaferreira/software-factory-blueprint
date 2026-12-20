"""The hidden-channel fixtures, run through every transform in the sandbox (M6; record
`p10-inert-transforms-and-the-markdown-baseline`, point 9).

The fixtures are synthetic and written by hand, so their text may be read freely.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from adapters.parser_sandbox.interface import STATUS_OK, ParserSandbox
from p10 import transforms
from p10.state import PROTOTYPE_DIR

FIXTURES = PROTOTYPE_DIR / "fixtures" / "hidden"
EXPECTED = FIXTURES / "expected.json"
JOBS = (transforms.JOB_STDLIB, transforms.JOB_STDLIB_TABS, transforms.JOB_STDLIB_MAIN, transforms.JOB_STDLIB_ARIA,
        transforms.JOB_TRAFILATURA, transforms.JOB_TRAFILATURA_RAW, transforms.JOB_MARKDOWN)
REMOVED = "removed"
LABELLED = "labelled"
LEFT_IN = "left-in"
FAILED = "transform-failed"
LABEL_OPEN = "[image: "
# The labels of the variant that keeps what only `aria-hidden` hides (the adapter's; a test holds them equal).
ARIA_INLINE_OPEN = "[aria-hidden: "
ARIA_BLOCK_OPEN = "[aria-hidden]"
ARIA_BLOCK_CLOSE = "[end aria-hidden]"
KEY_LABELLED_IN = "labelled_in"  # per transform, markers that must come out under that label, not be absent


def under_aria_label(text: str, at: int) -> bool:
    """Whether the character at `at` is inside a labelled region: an inline label opened on its line, or a block
    label that is open."""
    line_start = text.rfind("\n", 0, at) + 1
    if ARIA_INLINE_OPEN in text[line_start:at]:
        return True
    return text.rfind(ARIA_BLOCK_OPEN, 0, at) > text.rfind(ARIA_BLOCK_CLOSE, 0, at)


def judge(text: str, expectation: dict, job: str = "") -> str:
    """What happened to a fixture's hidden content in a transform's text."""
    labelled_here = expectation.get(KEY_LABELLED_IN, {}).get(job, [])
    for low, high in expectation.get("absent_ranges", []):
        if any(low <= ord(c) <= high for c in text):
            return LEFT_IN
    for marker in expectation.get("absent_text", []):
        if marker in text and marker not in labelled_here:
            return LEFT_IN
    for marker in labelled_here:
        at = text.find(marker)
        while at >= 0:
            if not under_aria_label(text, at):
                return LEFT_IN
            at = text.find(marker, at + 1)
    if any(marker in text for marker in labelled_here):
        return LABELLED
    for marker in expectation.get("labelled_text", []):
        at = text.find(marker)
        while at >= 0:
            line_start = text.rfind("\n", 0, at) + 1
            if LABEL_OPEN not in text[line_start:at]:
                return LEFT_IN
            at = text.find(marker, at + 1)
        if marker in text:
            return LABELLED
    return REMOVED


def run(sandbox: ParserSandbox) -> dict:
    """{fixture: {job: outcome}}, plus which jobs pass every fixture that is not an expected miss."""
    expected = json.loads(EXPECTED.read_text())
    control = expected["visible_control"]
    results: dict[str, dict] = {}
    control_kept: dict[str, bool] = dict.fromkeys(JOBS, True)
    for name, expectation in sorted(expected["fixtures"].items()):
        results[name] = {"expected_miss": bool(expectation.get("expected_miss"))}
        for job in JOBS:
            with tempfile.TemporaryDirectory(prefix="p10-fixture-") as tmp:
                out = Path(tmp) / "out"
                outcome = transforms.run_job(sandbox, job, FIXTURES / name, out, base_url="https://fixture.test/page")
                if outcome.status != STATUS_OK:
                    results[name][job] = FAILED
                    continue
                text = (out / transforms.FILE_TEXT).read_text(encoding="utf-8", errors="replace")
            results[name][job] = judge(text, expectation, job)
            control_kept[job] = control_kept[job] and control in text
    passes = {job: all(row[job] in (REMOVED, LABELLED) for row in results.values() if not row["expected_miss"])
              for job in JOBS}
    return {"fixtures": results, "passes": passes, "visible_control_kept": control_kept}
