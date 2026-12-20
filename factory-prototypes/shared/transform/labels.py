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


def finish(text: str) -> tuple[str, dict]:
    """The text as delivered, and how many page brackets were defused: per label form, and inside labels."""
    counts = empty_counts()
    depth = 0

    def settle(match: re.Match) -> str:
        nonlocal depth
        char = match.group()
        if char == OPEN:
            depth += 1
            return BRACKET_OPEN
        if char == CLOSE:
            depth = max(depth - 1, 0)
            return BRACKET_CLOSE
        if depth:
            counts[IN_LABEL] += 1
            return DEFUSED_OPEN if char == BRACKET_OPEN else DEFUSED_CLOSE
        if char == BRACKET_OPEN:
            name = reads_as(text, match.end())
            if name:
                counts[name] += 1
                return DEFUSED_OPEN
        return char

    return _BRACKETS.sub(settle, text), counts
