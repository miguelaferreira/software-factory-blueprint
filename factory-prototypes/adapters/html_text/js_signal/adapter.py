"""Signs that a page's content needs JavaScript (record `p10-four-bias-checks`, point 4).

No text is produced. The metadata says how much visible text the page has against how much inline script, whether an
application root element is empty, and whether a `noscript` element warns about JavaScript. Z3 code: runs only inside
the parser sandbox.
"""

from __future__ import annotations

import platform
import re

from adapters.html_text.interface import Transformed
from transform import htmltree as ht

ROOT_IDS = frozenset({"root", "app", "__next"})
NOT_TEXT = frozenset({"script", "style", "template", "head", "noscript"})
WS = re.compile(r"\s+")
WARNING_WORD = "javascript"


def _visible_chars(node: ht.Node) -> int:
    total = 0
    stack: list = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            total += len(WS.sub(" ", item).strip())
        elif item.tag not in NOT_TEXT and not item.hidden:
            stack.extend(item.children)
    return total


class JsSignal:
    name = "js-signal"
    version = f"1 (html.parser, Python {platform.python_version()})"

    def transform(self, html: bytes, base_url: str, declared_charset: str = "") -> Transformed:
        root, _ = ht.parse(ht.decode(html, declared_charset))
        scripts = list(ht.find_all(root, {"script"}))
        roots = [n for n in ht.find_all(root, frozenset(ht.BLOCK) | {"span"})
                 if (n.attrs.get("id") or "").strip() in ROOT_IDS]
        warnings = [n for n in ht.find_all(root, {"noscript"}) if WARNING_WORD in n.text().lower()]
        meta = {
            "visible_text_chars": _visible_chars(root),
            "inline_script_bytes": sum(len(s.text().encode("utf-8", "replace")) for s in scripts),
            "script_elements": len(scripts),
            "external_scripts": sum(1 for s in scripts if s.attrs.get("src")),
            "application_roots": len(roots),
            "empty_application_root": any(_visible_chars(n) == 0 for n in roots),
            "noscript_warning": bool(warnings),
        }
        return Transformed("", meta)
