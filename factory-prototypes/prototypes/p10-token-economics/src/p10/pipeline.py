"""What every step needs to know about the corpus: which pages are usable, which transform is primary, where results
are kept. No model, no network."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from adapters.parser_sandbox.interface import STATUS_OK
from factory.ledger import Ledger
from p10 import corpus, transforms
from p10.state import p10_state
from p10.store import Records

EMPTY_CHARS = 500  # an inert text under this is "nothing useful" (guess, tagged in M2)
EMPTY = "empty"
INTERSTITIAL = "interstitial"
LOGIN = "login-redirect"
TRANSFORM_FAILED = "transform-failed"
USEFUL = "useful"
INTERSTITIAL_TITLE = re.compile(
    r"just a moment|attention required|access denied|are you a robot|verify you are human|captcha|"
    r"enable javascript|sign in|log in|403 forbidden|too many requests|security check", re.I)
LOGIN_PATH = re.compile(r"/(login|signin|sign-in|sso|auth)(/|$|\?)", re.I)
PRIMARY_FILE = "primary.json"
# Signs that a page's content needs JavaScript (record `p10-four-bias-checks`, point 4). The thresholds are guesses.
JS_THIN_TEXT_CHARS = 2000
JS_SCRIPT_TO_TEXT = 50
SIGN_EMPTY_ROOT = "empty-application-root"
SIGN_NOSCRIPT = "noscript-warning-and-thin-text"
SIGN_SCRIPT_HEAVY = "script-outweighs-thin-text"


def javascript_signs(meta: dict) -> list[str]:
    """Which of the three signs a page's `js-signal` metadata shows. Any one flags the page."""
    if not meta:
        return []
    text, script = meta.get("visible_text_chars", 0), meta.get("inline_script_bytes", 0)
    thin = text < JS_THIN_TEXT_CHARS
    signs = []
    if meta.get("empty_application_root"):
        signs.append(SIGN_EMPTY_ROOT)
    if meta.get("noscript_warning") and thin:
        signs.append(SIGN_NOSCRIPT)
    if thin and script >= JS_SCRIPT_TO_TEXT * max(text, 1):
        signs.append(SIGN_SCRIPT_HEAVY)
    return signs
TIE_POINTS = 0.02


@dataclass(frozen=True)
class Page:
    id: str
    source_class: str
    sha256: str
    row: dict

    @property
    def source(self) -> Path:
        return corpus.object_path(self.sha256)


class Workspace:
    """The frozen corpus plus the stores a run writes."""

    def __init__(self):
        self.state = p10_state()
        self.manifest = corpus.load_manifest()
        self.seed = corpus.manifest_hash()
        self.pages = [Page(r["id"], r["class"], r["sha256"], r) for r in corpus.fetched(self.manifest)]

    def ledger(self) -> Ledger:
        return Ledger(self.state / "ledgers" / "harness.jsonl")

    def store(self, name: str) -> Records:
        return Records(self.state / "runs" / "main" / f"{name}.jsonl")

    # -- per page, per job -------------------------------------------------------------------------------------

    def outcome(self, page: Page, job: str):
        return transforms.cached_outcome(transforms.derived_dir(job, page.sha256), job)

    def ok(self, page: Page, job: str) -> bool:
        return self.outcome(page, job).status == STATUS_OK

    def meta(self, page: Page, job: str) -> dict:
        return transforms.read_meta(transforms.derived_dir(job, page.sha256))

    def text(self, page: Page, job: str) -> str:
        return transforms.text_of(job, page.sha256)

    def raw_text(self, page: Page) -> str:
        """R0: the bytes as fetched, decoded as the response declared (UTF-8 with replacement otherwise)."""
        raw = page.source.read_bytes()
        try:
            return raw.decode(page.row.get("charset") or "utf-8")
        except (LookupError, UnicodeDecodeError):
            return raw.decode("utf-8", "replace")

    def usefulness(self, page: Page, job: str) -> str:
        """M2's verdict on one page's inert text: useful, or why not. Deterministic."""
        if not self.ok(page, job):
            return TRANSFORM_FAILED
        title = str(self.meta(page, transforms.JOB_STDLIB).get("title", ""))
        if LOGIN_PATH.search(page.row.get("final_url", "")) and not LOGIN_PATH.search(page.row.get("url", "")):
            return LOGIN
        chars = (transforms.derived_dir(job, page.sha256) / transforms.FILE_TEXT).stat().st_size
        if chars < EMPTY_CHARS:
            return EMPTY
        if INTERSTITIAL_TITLE.search(title) and chars < 4 * EMPTY_CHARS:
            return INTERSTITIAL
        return USEFUL

    # -- the primary inert transform ---------------------------------------------------------------------------

    def primary_path(self) -> Path:
        return self.state / PRIMARY_FILE

    @cached_property
    def primary(self) -> str:
        """The inert transform R2, R3 and the answers are built on. Fixed once per corpus by `choose_primary`."""
        try:
            chosen = json.loads(self.primary_path().read_text())
            if (chosen.get("manifest") == self.seed and chosen.get("epochs") == transforms.EPOCHS
                    and chosen.get("primary") in transforms.INERT_CANDIDATES):
                return chosen["primary"]
        except (OSError, ValueError):
            pass
        return ""


def choose_primary(fixture_passes: dict[str, bool], kept_share: dict[str, float]) -> tuple[str, str]:
    """Record `p10-inert-transforms-and-the-markdown-baseline`, point 7. A transform that leaves a hidden-channel
    fixture in the text cannot be primary. If both pass, the one that keeps more of the corpus's visible code blocks
    and table cells wins; within two points, the factory-owned one (no supply chain)."""
    stdlib, other = transforms.JOB_STDLIB, transforms.JOB_TRAFILATURA
    passing = [job for job in (stdlib, other) if fixture_passes.get(job)]
    if not passing:
        return "", "neither transform passes the hidden-channel fixtures"
    if len(passing) == 1:
        return passing[0], "the only transform that passes every hidden-channel fixture"
    if kept_share.get(other, 0.0) > kept_share.get(stdlib, 0.0) + TIE_POINTS:
        return other, "both pass the fixtures; it keeps more visible code and table content"
    if kept_share.get(stdlib, 0.0) > kept_share.get(other, 0.0) + TIE_POINTS:
        return stdlib, "both pass the fixtures; it keeps more visible code and table content"
    return stdlib, "both pass the fixtures and keep the same share within two points; no supply chain"
