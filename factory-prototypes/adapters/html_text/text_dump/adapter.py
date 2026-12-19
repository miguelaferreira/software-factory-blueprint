"""All-text dump of a page (record `p10-inert-transforms-and-the-markdown-baseline`, point 8).

Every text node of the raw HTML in document order, hidden ones included, `script` and `style` excluded. Each run is
marked with its region, so the question writer's supporting quote can be checked to sit where the question's kind says.
The output text is a JSON list of `[region, text]`. Z3 code: runs only inside the parser sandbox.

The variant `text-dump-reasons` (record `p10-what-the-round-one-checks-changed`) writes a hidden run's region as
`hidden:<rule>`, the rule of the outermost hidden element it sits in, with `+tabpanel` when that element is a tab
panel.
"""

from __future__ import annotations

import json
import platform
import re

from adapters.html_text.interface import Transformed
from transform import htmltree as ht

REGION_PROSE = "prose"
REGION_CODE = "code"
REGION_TABLE = "table"
REGION_HIDDEN = "hidden"
REGIONS = (REGION_PROSE, REGION_CODE, REGION_TABLE, REGION_HIDDEN)
HIDDEN_BY = REGION_HIDDEN + ":{}"
IN_TAB_PANEL = "+tabpanel"
ROLE_TAB_PANEL = "tabpanel"
NOT_TEXT = frozenset({"script", "style", "template"})
WS = re.compile(r"[ \t\r\n\f\v]+")


def hidden_label(node: ht.Node) -> str:
    """The region of text under `node`, the outermost hidden element it sits in, in the `reasons` variant."""
    is_tab_panel = (node.attrs.get("role") or "").strip().lower() == ROLE_TAB_PANEL
    return HIDDEN_BY.format(node.hidden) + (IN_TAB_PANEL if is_tab_panel else "")


class TextDump:
    version = f"2 (html.parser, Python {platform.python_version()})"

    def __init__(self, reasons: bool = False):
        self.reasons = reasons
        self.name = "text-dump" + ("-reasons" if reasons else "")

    def transform(self, html: bytes, base_url: str, declared_charset: str = "") -> Transformed:
        root, _ = ht.parse(ht.decode(html, declared_charset))
        runs: list[list[str]] = []

        def emit(region: str, text: str, boundary: bool) -> None:
            if runs and runs[-1][0] == region:
                runs[-1][1] += ("\n" if boundary else "") + text
            else:
                runs.append([region, text])

        # Iterative walk: (item, the hidden region it is in or "", code, table); `boundary`: a block boundary was
        # crossed since the last text.
        stack: list = [(root, "", False, False)]
        boundary = False
        while stack:
            item, hidden, code, table = stack.pop()
            if isinstance(item, str):
                if item.strip() or code:
                    region = hidden or (REGION_CODE if code else REGION_TABLE if table else REGION_PROSE)
                    emit(region, item, boundary)
                    boundary = False
                continue
            if item.tag in NOT_TEXT:
                continue
            if item.tag in ht.BLOCK or item.tag == "br":
                boundary = True
            if not hidden and item.hidden:
                hidden = hidden_label(item) if self.reasons else REGION_HIDDEN
            code = code or item.tag in ("pre", "code")
            table = table or item.tag in ("td", "th")
            for child in reversed(item.children):
                stack.append((child, hidden, code, table))
        runs = [[region, text] for region, text in runs if text.strip()]
        chars = {region: 0 for region in REGIONS}
        for region, text in runs:
            chars[region] = chars.get(region, 0) + len(WS.sub(" ", text).strip())
        return Transformed(json.dumps(runs, ensure_ascii=False), {"runs": len(runs), "region_chars": chars})
