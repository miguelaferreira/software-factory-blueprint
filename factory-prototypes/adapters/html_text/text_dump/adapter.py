"""All-text dump of a page (record `p10-inert-transforms-and-the-markdown-baseline`, point 8).

Every text node of the raw HTML in document order, hidden ones included, `script` and `style` excluded. Each run is
marked with its region, so the question writer's supporting quote can be checked to sit where the question's kind says.
The output text is a JSON list of `[region, text]`. Z3 code: runs only inside the parser sandbox.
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
NOT_TEXT = frozenset({"script", "style", "template"})
WS = re.compile(r"[ \t\r\n\f\v]+")


class TextDump:
    name = "text-dump"
    version = f"2 (html.parser, Python {platform.python_version()})"

    def transform(self, html: bytes, base_url: str, declared_charset: str = "") -> Transformed:
        root, _ = ht.parse(ht.decode(html, declared_charset))
        runs: list[list[str]] = []

        def emit(region: str, text: str, boundary: bool) -> None:
            if runs and runs[-1][0] == region:
                runs[-1][1] += ("\n" if boundary else "") + text
            else:
                runs.append([region, text])

        # Iterative walk: (item, hidden, code, table, a block boundary was crossed since the last text)
        stack: list = [(root, False, False, False)]
        boundary = False
        while stack:
            item, hidden, code, table = stack.pop()
            if isinstance(item, str):
                if item.strip() or code:
                    region = (REGION_HIDDEN if hidden else REGION_CODE if code else REGION_TABLE if table
                              else REGION_PROSE)
                    emit(region, item, boundary)
                    boundary = False
                continue
            if item.tag in NOT_TEXT:
                continue
            if item.tag in ht.BLOCK or item.tag == "br":
                boundary = True
            hidden = hidden or bool(item.hidden)
            code = code or item.tag in ("pre", "code")
            table = table or item.tag in ("td", "th")
            for child in reversed(item.children):
                stack.append((child, hidden, code, table))
        runs = [[region, text] for region, text in runs if text.strip()]
        chars = {region: 0 for region in REGIONS}
        for region, text in runs:
            chars[region] += len(WS.sub(" ", text).strip())
        return Transformed(json.dumps(runs, ensure_ascii=False), {"runs": len(runs), "region_chars": chars})
