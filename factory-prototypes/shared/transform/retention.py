"""How much of a page's visible code and table content a delivery kept (Z3 code, stdlib only).

The reference is the page itself: every `pre` block and table cell that no hidden element contains, read without the
text of hidden, script, style or control elements inside it. A code block counts as kept when the start of its text,
with whitespace removed, is found in the delivery. A table cell counts as kept when every one of its text fragments
is found: a transform may put a link handle or code marks between fragments, and that is not a loss. Both sides go
through the Unicode normaliser first and lose their backslashes (Markdown escapes). The same yardstick is used for every transform, so none is judged by its own
account of what it kept.
"""

from __future__ import annotations

import re

from transform import htmltree as ht
from transform.normalise import normalise

WS = re.compile(r"\s+")
NOT_VISIBLE = frozenset({"script", "style", "template", "head"})
NOT_CONTENT = NOT_VISIBLE | {"button", "select", "textarea", "svg", "input"}
MIN_FRAGMENT_CHARS = 3
PROBE_CHARS = 200  # the first characters of a block are what is searched for


def _squash(text: str) -> str:
    """Whitespace and backslashes removed: a transform may escape `|`, `_` or `*`, and that is not a loss."""
    return WS.sub("", normalise(text)[0]).replace("\\", "")


def _visible(node: ht.Node) -> bool:
    return not ht.inside_hidden(node) and not any(a.tag in NOT_VISIBLE for a in node.ancestors())


def _fragments(node: ht.Node) -> list[str]:
    """The node's text nodes in order, leaving out what is hidden or is not content."""
    out: list[str] = []
    stack: list = list(reversed(node.children))
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            out.append(item)
        elif not item.hidden and item.tag not in NOT_CONTENT:
            stack.extend(reversed(item.children))
    return out


def retention(html: str, delivered: str) -> dict:
    root, _ = ht.parse(html)
    haystack = _squash(delivered)
    out = {"pre_visible": 0, "pre_kept": 0, "pre_chars_visible": 0, "pre_chars_kept": 0,
           "cells_visible": 0, "cells_kept": 0}
    for pre in ht.find_all(root, {"pre"}):
        text = _squash("".join(_fragments(pre)))
        if not text or not _visible(pre):
            continue
        out["pre_visible"] += 1
        out["pre_chars_visible"] += len(text)
        if text[:PROBE_CHARS] in haystack:
            out["pre_kept"] += 1
            out["pre_chars_kept"] += len(text)
    for cell in ht.find_all(root, {"td", "th"}):
        if not _visible(cell):
            continue
        pieces = [p for p in (_squash(f) for f in _fragments(cell)) if len(p) >= MIN_FRAGMENT_CHARS]
        if not pieces:
            continue
        out["cells_visible"] += 1
        out["cells_kept"] += all(p[:PROBE_CHARS] in haystack for p in pieces)
    return out
