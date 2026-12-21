"""The labels a transform writes into delivered text, and the one pass that keeps page text from producing them (Z3
code, stdlib only; record `p10-labels-page-text-cannot-forge`).

A label says something about the text that the page did not say: this was a hidden tab panel, this is an image's alt
text, this is a link. A reader can trust that only if the page cannot write the same characters. So:

- every label form is in `FORMS`, and a transform writes labels only through a form's `write`;
- a written label carries two private-use placeholders for its brackets until the text is finished;
- `page` is applied to page text as it comes off the tree, so the page cannot write a placeholder;
- `finish` runs on the finished text, after the normaliser: a page `[` that begins something that reads as a label
  becomes `(`, every page bracket inside a label becomes `(` or `)`, and the placeholders become the real brackets.

The pass runs last because a label can be assembled: from pieces in different elements, by collapsed white space,
or by a character the normaliser removes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

OPEN = "\ue001"  # stands for a label's opening bracket until `finish`
CLOSE = "\ue002"  # and for its closing bracket
PAGE_STAND_IN = "\ue003"  # what a page's own OPEN or CLOSE becomes: private use still, so the normaliser removes it
PLACEHOLDERS = frozenset({OPEN, CLOSE})
BRACKET_OPEN = "["
BRACKET_CLOSE = "]"
DEFUSED_OPEN = "("
DEFUSED_CLOSE = ")"
VALUE = "{}"  # where a form's value goes
IN_LABEL = "in-label-bracket"  # a page bracket inside a label that wraps page text


@dataclass(frozen=True)
class Form:
    name: str  # the key of its count in `meta`
    body: str  # what the writer puts between the brackets
    reads_as: str  # a regular expression: what, after a `[` in page text, reads as this label

    def write(self, value: object = "") -> str:
        """The label, with placeholders for its brackets. `value` may hold labels written the same way."""
        return OPEN + self.body.replace(VALUE, str(value)) + CLOSE

    def shown(self, value: object = "") -> str:
        """The label as it stands in delivered text."""
        return BRACKET_OPEN + self.body.replace(VALUE, str(value)) + BRACKET_CLOSE

    @property
    def opening(self) -> str:
        """How the label starts in delivered text, up to where its value goes."""
        return BRACKET_OPEN + self.body.split(VALUE)[0]


TAB_PANEL = Form("hidden-tab-panel", "hidden tab panel", r"\s*hidden\s+tab\s+panel\s*\]")
ARIA_BLOCK_OPEN = Form("aria-hidden-open", "aria-hidden", r"\s*aria\s*-\s*hidden\s*\]")
ARIA_BLOCK_CLOSE = Form("aria-hidden-close", "end aria-hidden", r"\s*end\s+aria\s*-\s*hidden\s*\]")
ARIA_INLINE = Form("aria-hidden-inline", "aria-hidden: " + VALUE, r"\s*aria\s*-\s*hidden\s*:")
IMAGE = Form("image", "image: " + VALUE, r"\s*image\s*:")
LINK = Form("link-handle", "L" + VALUE, r"\s*L\d+\s*\]")
FORMS = (TAB_PANEL, ARIA_BLOCK_OPEN, ARIA_BLOCK_CLOSE, ARIA_INLINE, IMAGE, LINK)

_GROUPS = {f"form{index}": form for index, form in enumerate(FORMS)}
# Looser than what is written: any case, any white space. Defusing too much costs one character.
_READS_AS = re.compile("|".join(f"(?P<{group}>{form.reads_as})" for group, form in _GROUPS.items()), re.IGNORECASE)
_BRACKETS = re.compile("[" + re.escape(OPEN + CLOSE + BRACKET_OPEN + BRACKET_CLOSE) + "]")
_PAGE = str.maketrans({OPEN: PAGE_STAND_IN, CLOSE: PAGE_STAND_IN})


def page(text: str) -> str:
    """Page text with no placeholder in it. One character for one, so nothing else about the text moves."""
    return text.translate(_PAGE)


def reads_as(text: str, at: int = 0) -> str:
    """The name of the label form that the text after a `[` reads as, starting at `at`, or ""."""
    found = _READS_AS.match(text, at)
    return _GROUPS[found.lastgroup].name if found else ""


def empty_counts() -> dict:
    return {**{form.name: 0 for form in FORMS}, IN_LABEL: 0}


def finish(text: str, sealable: bool = False) -> tuple[str, dict]:
    """The text as delivered, and how many page brackets were defused: per label form, and inside labels.

    With `sealable` (the tagged mode, record `p11-labels-that-carry-a-tag-the-page-cannot-know`) the label
    placeholders are kept for `seal`, page brackets inside a label are still defused, and page text outside labels
    is left exactly as it is. Such a text is never delivered as it stands."""
    counts = empty_counts()
    depth = 0

    def settle(match: re.Match) -> str:
        nonlocal depth
        char = match.group()
        if char == OPEN:
            depth += 1
            return OPEN if sealable else BRACKET_OPEN
        if char == CLOSE:
            depth = max(depth - 1, 0)
            return CLOSE if sealable else BRACKET_CLOSE
        if depth:
            counts[IN_LABEL] += 1
            return DEFUSED_OPEN if char == BRACKET_OPEN else DEFUSED_CLOSE
        if sealable:
            return char
        if char == BRACKET_OPEN:
            name = reads_as(text, match.end())
            if name:
                counts[name] += 1
                return DEFUSED_OPEN
        return char

    return _BRACKETS.sub(settle, text), counts


# The tagged mode (record `p11-labels-that-carry-a-tag-the-page-cannot-know`). A block of its own; the default mode
# above is unchanged. `tag_for` and `seal` run in Z1: the secret and the tag never enter the parser sandbox.
TAG_LENGTH = 4
TAG_SEPARATOR = " "
WRAP_MARK = ": "  # a form whose body has this before its value wraps page text; the tag goes before the mark
UNSEALED = "unsealed-label"


def _head(form: Form) -> tuple[str, str]:
    """(a pattern for what the writer puts before the tag, what must follow it) for one form."""
    before, has_value, _ = form.body.partition(VALUE)
    if has_value and before.endswith(WRAP_MARK):
        return re.escape(before[:-len(WRAP_MARK)]), re.escape(WRAP_MARK)
    if has_value:  # the value is part of the name (a link handle's number)
        return re.escape(before) + r"\d+", re.escape(CLOSE)
    return re.escape(form.body), re.escape(CLOSE)


_HEADS = re.compile(re.escape(OPEN) + "(?:" + "|".join(
    f"(?P<{group}>{_head(form)[0]})(?={_head(form)[1]})" for group, form in _GROUPS.items()) + ")")


def tag_for(secret: bytes, content_hash: str) -> str:
    """The tag for one page's labels: a short keyed hash of the page's content hash. Lower-case letters and 2-7."""
    import base64
    import hashlib
    import hmac
    digest = hmac.new(secret, content_hash.encode(), hashlib.sha256).digest()
    return base64.b32encode(digest).decode().lower()[:TAG_LENGTH]


def tagged(form: Form, tag: str, value: object = "") -> str:
    """The label as it stands in a sealed delivery."""
    sealed, _ = seal(form.write(value), tag)
    return sealed


def seal(text: str, tag: str) -> tuple[str, dict]:
    """A sealable text with every label given its brackets and the tag, and how many labels of each form it holds.
    Raises if a label is not one of the forms or a placeholder is left: such a text must not be delivered."""
    counts = {form.name: 0 for form in FORMS}

    def settle(match: re.Match) -> str:
        counts[_GROUPS[match.lastgroup].name] += 1
        return BRACKET_OPEN + match.group(match.lastgroup) + TAG_SEPARATOR + tag

    sealed = _HEADS.sub(settle, text)
    if OPEN in sealed:
        raise ValueError(UNSEALED)
    return sealed.replace(CLOSE, BRACKET_CLOSE), counts
