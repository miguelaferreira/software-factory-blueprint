"""Factory-owned inert transform on the stdlib's `html.parser` (R1; record
`p10-inert-transforms-and-the-markdown-baseline`, point 4).

Removes scripts, styles, comments, metadata, embedded objects, form controls and every element hidden by something a
parser can see. Keeps headings, paragraphs, lists, code blocks and tables. Links become handles, images their alt
text. Z3 code: runs only inside the parser sandbox.
"""

from __future__ import annotations

import platform
import re
from urllib.parse import urljoin, urlsplit

from adapters.html_text.interface import Transformed
from transform import htmltree as ht
from transform.normalise import normalise

DROPPED = frozenset({"script", "style", "template", "head", "svg", "iframe", "object", "embed", "canvas", "input",
                     "select", "textarea", "button", "datalist", "link", "meta", "audio", "video", "map"})
CONTAINERS = frozenset({"address", "article", "aside", "body", "details", "div", "dl", "fieldset", "figcaption",
                        "figure", "footer", "form", "header", "html", "main", "nav", "p", "section", "summary",
                        "caption", "#document"})
BLOCKS = CONTAINERS | frozenset(ht.HEADINGS) | {"pre", "ul", "ol", "li", "blockquote", "table", "hr", "dt", "dd",
                                                "thead", "tbody", "tfoot", "tr", "td", "th"}
WS = re.compile(r"[ \t\r\n\f\v]+")
LANG_CLASS = re.compile(r"^(?:language|lang|highlight|brush:|sourceCode)[-:]?([A-Za-z0-9+#_.-]{1,24})$")
BREAK = "\ue000"  # stands for a <br> until whitespace is collapsed
TAB_LABEL = "[hidden tab panel]"
TRUNCATED_LABEL = "[image: {}]"
MAX_LINKS = 5000
MAX_URL = 2000
MAX_TITLE = 300
LINK_SCHEMES = ("http", "https")


def _collapse(text: str) -> str:
    return WS.sub(" ", text).strip().replace(f" {BREAK} ", "\n").replace(f"{BREAK} ", "\n").replace(
        f" {BREAK}", "\n").replace(BREAK, "\n")


def _indent(block: str, prefix: str) -> str:
    return "\n".join(prefix + line if line else line for line in block.split("\n"))


class _Renderer:
    def __init__(self, base_url: str, keep_hidden_tabpanels: bool):
        self.base_url = base_url
        self.keep_tabs = keep_hidden_tabpanels
        self.links: dict[str, str] = {}
        self._ids: dict[str, str] = {}
        self.removed = {reason: {"elements": 0, "chars": 0} for reason in ht.HIDDEN_REASONS}
        self.dropped_tags = 0
        self.pre_hidden = 0
        self.pre_hidden_chars = 0
        self.pre_hidden_in_tabpanel = 0
        self.cells_hidden = 0
        self.tabpanels_kept = 0
        self.images = 0
        self.images_with_alt = 0
        self.links_dropped = 0

    # -- what is removed ---------------------------------------------------------------------------------------

    def _skip(self, node: ht.Node) -> bool:
        if node.tag in DROPPED:
            self.dropped_tags += 1
            return True
        if not node.hidden:
            return False
        is_tab = (node.attrs.get("role") or "").strip().lower() == "tabpanel"
        if self.keep_tabs and is_tab:
            self.tabpanels_kept += 1
            return False
        bucket = self.removed[node.hidden]
        bucket["elements"] += 1
        bucket["chars"] += len(WS.sub(" ", node.text()).strip())
        for pre in ht.find_all(node, {"pre"}):
            self.pre_hidden += 1
            self.pre_hidden_chars += len(pre.text())
            self.pre_hidden_in_tabpanel += is_tab or any(
                (a.attrs.get("role") or "").lower() == "tabpanel" for a in pre.ancestors())
        self.cells_hidden += sum(1 for _ in ht.find_all(node, {"td", "th"}))
        return True

    def visible_text(self, node: ht.Node) -> str:
        """The text of a code element without what is hidden or dropped inside it. A `pre` is taken as it is
        written, but a hidden span in it is still hidden, and a copy button in it is still a button."""
        parts: list[str] = []
        stack: list = list(reversed(node.children))
        while stack:
            item = stack.pop()
            if isinstance(item, str):
                parts.append(item)
            elif item.tag == "br":
                parts.append("\n")
            elif not self._skip(item):
                stack.extend(reversed(item.children))
        return "".join(parts)

    # -- inline ------------------------------------------------------------------------------------------------

    def _handle(self, href: str) -> str:
        if not href or href.startswith("#"):
            return ""
        url = urljoin(self.base_url, href.strip())
        if urlsplit(url).scheme not in LINK_SCHEMES or len(url) > MAX_URL:
            self.links_dropped += 1
            return ""
        if url not in self._ids:
            if len(self._ids) >= MAX_LINKS:
                self.links_dropped += 1
                return ""
            self._ids[url] = f"L{len(self._ids) + 1}"
            self.links[self._ids[url]] = url
        return self._ids[url]

    def inline(self, node: ht.Node) -> str:
        parts: list[str] = []
        for child in node.children:
            if isinstance(child, str):
                parts.append(child)
            elif self._skip(child):
                continue
            elif child.tag == "br":
                parts.append(f" {BREAK} ")
            elif child.tag == "img":
                self.images += 1
                alt = WS.sub(" ", child.attrs.get("alt") or "").strip()
                if alt:
                    self.images_with_alt += 1
                    parts.append(" " + TRUNCATED_LABEL.format(alt) + " ")
            elif child.tag == "code":
                text = WS.sub(" ", self.visible_text(child)).strip()
                if text:
                    fence = "``" if "`" in text else "`"
                    parts.append(f"{fence}{text}{fence}")
            elif child.tag == "a":
                text = _collapse(self.inline(child))
                handle = self._handle(child.attrs.get("href") or "")
                if text:
                    parts.append(f"{text} [{handle}]" if handle else text)
            elif child.tag == "pre":
                parts.append(" " + WS.sub(" ", self.visible_text(child)) + " ")
            else:
                inner = self.inline(child)
                parts.append(f" {inner} " if child.tag in BLOCKS else inner)
        return "".join(parts)

    # -- blocks ------------------------------------------------------------------------------------------------

    def children(self, node: ht.Node) -> list[str]:
        blocks: list[str] = []
        run: list = []

        def flush():
            if run:
                text = _collapse(self.inline(ht.Node("#run", children=list(run))))
                run.clear()
                if text:
                    blocks.append(text)

        for child in node.children:
            if isinstance(child, str) or child.tag not in BLOCKS:
                run.append(child)
            elif not self._skip(child):
                flush()
                if child.hidden:  # only a kept tab panel gets here
                    blocks.append(TAB_LABEL)
                blocks.extend(self.block(child))
        flush()
        return blocks

    def block(self, node: ht.Node) -> list[str]:
        tag = node.tag
        if tag in ht.HEADINGS:
            text = _collapse(self.inline(node)).replace("\n", " ")
            return [f"{'#' * int(tag[1])} {text}"] if text else []
        if tag == "pre":
            return self._pre(node)
        if tag in ("ul", "ol"):
            return self._list(node, ordered=tag == "ol")
        if tag == "blockquote":
            inner = "\n\n".join(self.children(node))
            return [_indent(inner, "> ")] if inner else []
        if tag == "table":
            return self._table(node)
        if tag == "hr":
            return ["---"]
        if tag == "dd":
            inner = "\n\n".join(self.children(node))
            return [_indent(inner, "  ")] if inner else []
        return self.children(node)

    def _pre(self, node: ht.Node) -> list[str]:
        text = self.visible_text(node).strip("\n")
        if not text.strip():
            return []
        language = ""
        for candidate in [node, *[c for c in node.children if isinstance(c, ht.Node)], *list(node.ancestors())[:2]]:
            for name in candidate.classes():
                found = LANG_CLASS.match(name)
                if found and not language:
                    language = found.group(1).lower()
        fence = "```"
        while fence in text:
            fence += "`"
        return [f"{fence}{language}\n{text}\n{fence}"]

    def _list(self, node: ht.Node, ordered: bool) -> list[str]:
        lines: list[str] = []
        number = 0
        for child in node.children:
            if isinstance(child, str) or self._skip(child):
                continue
            item = self.children(child) if child.tag == "li" else self.block(child)
            if not item:
                continue
            number += 1
            marker = f"{number}. " if ordered else "- "
            lines.append(marker + _indent(item[0], " " * len(marker))[len(marker):])
            lines.extend(_indent(extra, " " * len(marker)) for extra in item[1:])
        return ["\n".join(lines)] if lines else []

    def _table(self, node: ht.Node) -> list[str]:
        rows: list[str] = []
        pending: list[ht.Node] = [node]
        while pending:
            current = pending.pop(0)
            for child in current.children:
                if isinstance(child, str) or self._skip(child):
                    continue
                if child.tag == "tr":
                    cells, header = [], False
                    for cell in child.children:
                        if isinstance(cell, ht.Node) and cell.tag in ("td", "th") and not self._skip(cell):
                            header = header or cell.tag == "th"
                            text = " ".join(self.children(cell)).replace("\n", " ").replace("|", "\\|")
                            cells.append(text)
                    if cells:
                        rows.append("| " + " | ".join(cells) + " |")
                        if header and len(rows) == 1:
                            rows.append("|" + " --- |" * len(cells))
                elif child.tag == "caption":
                    rows.extend(self.children(child))
                elif child.tag != "table":
                    pending.append(child)
        return ["\n".join(rows)] if rows else []


def _totals(root: ht.Node) -> dict:
    pres = list(ht.find_all(root, {"pre"}))
    panels = [n for n in ht.find_all(root, frozenset(ht.BLOCK) | {"span"})
              if (n.attrs.get("role") or "").strip().lower() == "tabpanel"]
    return {
        "pre_total": len(pres),
        "pre_chars_total": sum(len(p.text()) for p in pres),
        "cells_total": sum(1 for _ in ht.find_all(root, {"td", "th"})),
        "tabpanels_total": len(panels),
        "tabpanels_hidden": sum(1 for p in panels if ht.inside_hidden(p)),
    }


def _main(root: ht.Node) -> ht.Node | None:
    """The page's one main region, if it names exactly one and it is not hidden."""
    mains = [n for n in ht.find_all(root, frozenset(ht.BLOCK))
             if n.tag == "main" or (n.attrs.get("role") or "").strip().lower() == "main"]
    outer = [m for m in mains if not any(a in mains for a in m.ancestors())]
    if not outer:
        articles = list(ht.find_all(root, {"article"}))
        outer = [a for a in articles if not any(x in articles for x in a.ancestors())]
    if len(outer) == 1 and not ht.inside_hidden(outer[0]):
        return outer[0]
    return None


class InertStdlib:
    version = f"2 (html.parser, Python {platform.python_version()})"

    def __init__(self, keep_hidden_tabpanels: bool = False, main_only: bool = False):
        self.keep_hidden_tabpanels = keep_hidden_tabpanels
        self.main_only = main_only
        self.name = "inert-stdlib" + ("-tabs" if keep_hidden_tabpanels else "") + ("-main" if main_only else "")

    def transform(self, html: bytes, base_url: str, declared_charset: str = "") -> Transformed:
        root, parse_meta = ht.parse(ht.decode(html, declared_charset))
        titles = list(ht.find_all(root, {"title"}))
        title = WS.sub(" ", titles[0].text()).strip()[:MAX_TITLE] if titles else ""
        renderer = _Renderer(base_url, self.keep_hidden_tabpanels)
        start = _main(root) if self.main_only else None
        blocks = renderer.block(start) if start is not None else renderer.children(root)
        text, unicode_meta = normalise("\n\n".join(blocks))
        meta = {
            "title": title,
            "links": renderer.links,
            "links_dropped": renderer.links_dropped,
            "hidden_removed": renderer.removed,
            "dropped_elements": renderer.dropped_tags,
            "pre_hidden": renderer.pre_hidden,
            "pre_hidden_chars": renderer.pre_hidden_chars,
            "pre_hidden_in_tabpanel": renderer.pre_hidden_in_tabpanel,
            "cells_hidden": renderer.cells_hidden,
            "tabpanels_kept": renderer.tabpanels_kept,
            "images": renderer.images,
            "images_with_alt": renderer.images_with_alt,
            "main_found": start is not None,
            "unicode": unicode_meta,
            "chars": len(text),
            **parse_meta,
            **_totals(root),
        }
        return Transformed(text, meta)
