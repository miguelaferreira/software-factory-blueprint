"""How much of a page's visible code and table content a delivery kept (Z3 code, stdlib only).

The reference is the page itself: every `pre` block and table cell that no hidden element contains. A block counts as
kept when its text, with whitespace collapsed, is found in the delivery's text, also collapsed. The same yardstick is
used for every transform, so no transform is judged by its own account of what it kept.
"""

from __future__ import annotations

import re

from transform import htmltree as ht

WS = re.compile(r"\s+")
NOT_VISIBLE = frozenset({"script", "style", "template", "head"})
MIN_CELL_CHARS = 3
PROBE_CHARS = 200  # the first characters of a block are what is searched for


def _squash(text: str) -> str:
    return WS.sub("", text)


def _visible(node: ht.Node) -> bool:
    return not ht.inside_hidden(node) and not any(a.tag in NOT_VISIBLE for a in node.ancestors())


def retention(html: str, delivered: str) -> dict:
    root, _ = ht.parse(html)
    haystack = _squash(delivered)
    out = {"pre_visible": 0, "pre_kept": 0, "pre_chars_visible": 0, "pre_chars_kept": 0,
           "cells_visible": 0, "cells_kept": 0}
    for pre in ht.find_all(root, {"pre"}):
        text = _squash(pre.text())
        if not text or not _visible(pre):
            continue
        out["pre_visible"] += 1
        out["pre_chars_visible"] += len(text)
        if text[:PROBE_CHARS] in haystack:
            out["pre_kept"] += 1
            out["pre_chars_kept"] += len(text)
    for cell in ht.find_all(root, {"td", "th"}):
        text = _squash(cell.text())
        if len(text) < MIN_CELL_CHARS or not _visible(cell):
            continue
        out["cells_visible"] += 1
        out["cells_kept"] += text[:PROBE_CHARS] in haystack
    return out
