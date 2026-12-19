"""A small HTML tree for the factory-owned transforms (Z3 code, stdlib only).

`html.parser` gives events; this module keeps an element stack with HTML's implied end tags, so "inside a hidden
element" and "inside a `pre`" mean what the page's author wrote in the common cases. It is not the tree a browser
builds (record `p10-inert-transforms-and-the-markdown-baseline`, known gap).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source",
                  "track", "wbr"})
BLOCK = frozenset({"address", "article", "aside", "blockquote", "body", "dd", "details", "div", "dl", "dt", "fieldset",
                   "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li",
                   "main", "nav", "ol", "p", "pre", "section", "summary", "table", "tbody", "td", "tfoot", "th",
                   "thead", "tr", "ul", "html", "head", "title", "caption"})
HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")
CLOSES_P = frozenset({"address", "article", "aside", "blockquote", "details", "div", "dl", "fieldset", "figcaption",
                      "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "main", "nav",
                      "ol", "p", "pre", "section", "table", "ul"})
# Opening one of these closes an open sibling of the listed kinds, up to the listed boundary.
IMPLIED_END = {
    "li": (("li",), ("ul", "ol")),
    "dt": (("dt", "dd"), ("dl",)),
    "dd": (("dt", "dd"), ("dl",)),
    "tr": (("tr", "td", "th"), ("table", "thead", "tbody", "tfoot")),
    "td": (("td", "th"), ("tr", "table")),
    "th": (("td", "th"), ("tr", "table")),
    "thead": (("thead", "tbody", "tfoot", "tr", "td", "th"), ("table",)),
    "tbody": (("thead", "tbody", "tfoot", "tr", "td", "th"), ("table",)),
    "tfoot": (("thead", "tbody", "tfoot", "tr", "td", "th"), ("table",)),
    "option": (("option",), ("select", "datalist")),
}
# Hidden by something a parser can see without a style engine.
HIDDEN_ATTR = "hidden-attr"
HIDDEN_ARIA = "aria-hidden"
HIDDEN_DISPLAY = "display-none"
HIDDEN_VISIBILITY = "visibility-hidden"
HIDDEN_OPACITY = "opacity-0"
HIDDEN_FONT = "font-size-0"
HIDDEN_COLOUR = "same-colour"
HIDDEN_REASONS = (HIDDEN_ATTR, HIDDEN_ARIA, HIDDEN_DISPLAY, HIDDEN_VISIBILITY, HIDDEN_OPACITY, HIDDEN_FONT,
                  HIDDEN_COLOUR)
COLOUR_NAMES = {"white": "#ffffff", "black": "#000000", "#fff": "#ffffff", "#000": "#000000",
                "rgb(255,255,255)": "#ffffff", "rgb(0,0,0)": "#000000", "transparent": "transparent"}
ZERO = re.compile(r"^0+(\.0+)?(px|em|rem|pt|%)?$")
META_CHARSET = re.compile(rb"<meta[^>]+charset\s*=\s*[\"']?\s*([A-Za-z0-9_\-]+)", re.I)
MAX_DEPTH = 200  # anything nested deeper is dropped and counted: a hidden element down there must not surface as text


@dataclass
class Node:
    tag: str
    attrs: dict = field(default_factory=dict)
    children: list = field(default_factory=list)  # Node | str
    parent: "Node | None" = None
    hidden: str = ""  # why this element itself is hidden, or ""

    def classes(self) -> list[str]:
        return (self.attrs.get("class") or "").split()

    def ancestors(self):
        node = self.parent
        while node is not None:
            yield node
            node = node.parent

    def text(self) -> str:
        parts: list[str] = []
        stack: list = [self]
        while stack:
            item = stack.pop()
            if isinstance(item, str):
                parts.append(item)
            else:
                stack.extend(reversed(item.children))
        return "".join(parts)


def _colour(value: str) -> str:
    value = re.sub(r"\s+", "", value.lower())
    return COLOUR_NAMES.get(value, value)


def style_declarations(style: str) -> dict[str, str]:
    declarations = {}
    for part in style.split(";"):
        name, sep, value = part.partition(":")
        if sep:
            declarations[name.strip().lower()] = value.replace("!important", "").strip().lower()
    return declarations


def hidden_reason(tag: str, attrs: dict, aria: bool = True) -> str:
    """The first rule that hides an element, or "". With `aria` off, `aria-hidden` is not a rule: what comes back
    is whichever other rule hides the element, if any."""
    if "hidden" in attrs:
        return HIDDEN_ATTR
    if aria and (attrs.get("aria-hidden") or "").strip().lower() == "true":
        return HIDDEN_ARIA
    style = style_declarations(attrs.get("style") or "")
    if not style:
        return ""
    if style.get("display") == "none":
        return HIDDEN_DISPLAY
    if style.get("visibility") in ("hidden", "collapse"):
        return HIDDEN_VISIBILITY
    if ZERO.match(style.get("opacity", "1")):
        return HIDDEN_OPACITY
    if ZERO.match(style.get("font-size", "1")):
        return HIDDEN_FONT
    colour = style.get("color")
    background = style.get("background-color") or style.get("background")
    if colour and background and _colour(colour) == _colour(background):
        return HIDDEN_COLOUR
    return ""


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#document")
        self.stack = [self.root]
        self.comments = 0
        self.comment_chars = 0
        self.overflow = 0  # open elements beyond MAX_DEPTH
        self.too_deep_chars = 0

    def _open_tags(self) -> list[str]:
        return [n.tag for n in self.stack]

    def _pop_to(self, index: int) -> None:
        del self.stack[index:]

    def _imply_end(self, tag: str) -> None:
        if tag in CLOSES_P:
            for i in range(len(self.stack) - 1, 0, -1):
                if self.stack[i].tag == "p":
                    self._pop_to(i)
                    break
                if self.stack[i].tag in BLOCK:
                    break
        rule = IMPLIED_END.get(tag)
        if rule:
            # Close every open element of the listed kinds up to the boundary, not only the innermost: a new row
            # after `<tr><td>text` with no end tags closes the cell and the row.
            closes, boundary = rule
            outermost = 0
            for i in range(len(self.stack) - 1, 0, -1):
                if self.stack[i].tag in boundary:
                    break
                if self.stack[i].tag in closes:
                    outermost = i
            if outermost:
                self._pop_to(outermost)

    def handle_starttag(self, tag, attrs):
        if self.overflow:
            self.overflow += tag not in VOID
            return None
        self._imply_end(tag)
        attributes = {k.lower(): (v if v is not None else "") for k, v in attrs}
        node = Node(tag, attributes, parent=self.stack[-1], hidden=hidden_reason(tag, attributes))
        if tag in VOID:
            self.stack[-1].children.append(node)
        elif len(self.stack) >= MAX_DEPTH:
            self.overflow = 1
        else:
            self.stack[-1].children.append(node)
            self.stack.append(node)
        return node

    def handle_startendtag(self, tag, attrs):
        node = self.handle_starttag(tag, attrs)
        if node is not None and self.stack[-1] is node:
            self.stack.pop()
        elif node is None and self.overflow and tag not in VOID:
            self.overflow -= 1

    def handle_endtag(self, tag):
        if self.overflow:
            self.overflow -= tag not in VOID
            return
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                self._pop_to(i)
                return

    def handle_data(self, data):
        if self.overflow:
            self.too_deep_chars += len(data)
        elif data:
            self.stack[-1].children.append(data)

    def handle_comment(self, data):
        self.comments += 1
        self.comment_chars += len(data)


def decode(raw: bytes, declared: str = "") -> str:
    """Bytes to text: the declared charset, else a `meta` charset in the first 4 KB, else UTF-8 with replacement."""
    candidates = [declared.strip().lower()] if declared.strip() else []
    found = META_CHARSET.search(raw[:4096])
    if found:
        candidates.append(found.group(1).decode("ascii", "replace").lower())
    for name in candidates:
        try:
            return raw.decode(name)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", "replace")


def parse(html: str) -> tuple[Node, dict]:
    builder = _Builder()
    builder.feed(html)
    builder.close()
    return builder.root, {"comments": builder.comments, "comment_chars": builder.comment_chars,
                          "too_deep_chars": builder.too_deep_chars}


def find_all(node: Node, tags: frozenset[str] | set[str]):
    stack = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            continue
        if item.tag in tags:
            yield item
        stack.extend(reversed(item.children))


def inside_hidden(node: Node) -> bool:
    """Whether `node` is a hidden element or sits inside one."""
    return bool(node.hidden) or any(ancestor.hidden for ancestor in node.ancestors())
