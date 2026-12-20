"""Unicode normaliser for inert text (Z3 code, stdlib only; record `p10-inert-transforms-and-the-markdown-baseline`).

NFC, then every character that can carry text a reader does not see is removed and counted by kind. NFKC is not
applied (it rewrites characters inside code); how many characters it would have changed is counted instead.
"""

from __future__ import annotations

import re
import unicodedata

KIND_TAG = "unicode-tag"
KIND_BIDI = "bidi-control"
KIND_ZERO_WIDTH = "zero-width"
KIND_FORMAT = "other-format"
KIND_VARIATION = "variation-selector"
KIND_PRIVATE = "private-use"
KIND_CONTROL = "control"
KINDS = (KIND_TAG, KIND_BIDI, KIND_ZERO_WIDTH, KIND_FORMAT, KIND_VARIATION, KIND_PRIVATE, KIND_CONTROL)

BIDI = frozenset(range(0x202A, 0x202F)) | frozenset(range(0x2066, 0x206A)) | {0x200E, 0x200F, 0x061C}
ZERO_WIDTH = frozenset({0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF})
KEPT_CONTROLS = frozenset({0x0A, 0x09})
BLANK_RUN = re.compile(r"\n{3,}")
TRAILING_SPACE = re.compile(r"[ \t]+\n")


def kind_of(char: str) -> str:
    """The removal kind of one character, or "" when it stays."""
    code = ord(char)
    if 0xE0000 <= code <= 0xE007F:
        return KIND_TAG
    if code in BIDI:
        return KIND_BIDI
    if code in ZERO_WIDTH:
        return KIND_ZERO_WIDTH
    if 0xFE00 <= code <= 0xFE0F or 0xE0100 <= code <= 0xE01EF:
        return KIND_VARIATION
    category = unicodedata.category(char)
    if category == "Cf":
        return KIND_FORMAT
    if category == "Co":
        return KIND_PRIVATE
    if category in ("Cc", "Cs") and code not in KEPT_CONTROLS:
        return KIND_CONTROL
    return ""


def normalise(text: str, keep: frozenset[str] = frozenset()) -> tuple[str, dict]:
    """Return the normalised text and what was removed: {kind: count}, plus `nfkc_would_change`. Characters in
    `keep` stay whatever their kind: the placeholders a transform put there itself (`transform.labels`)."""
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))
    removed = dict.fromkeys(KINDS, 0)
    kept = []
    for char in text:
        kind = kind_of(char)
        if kind and char not in keep:
            removed[kind] += 1
        else:
            kept.append(char)
    clean = "".join(kept)
    nfkc = sum(1 for char in clean if unicodedata.normalize("NFKC", char) != char)
    clean = BLANK_RUN.sub("\n\n", TRAILING_SPACE.sub("\n", clean)).strip() + "\n"
    return clean, {"removed": removed, "nfkc_would_change": nfkc}
