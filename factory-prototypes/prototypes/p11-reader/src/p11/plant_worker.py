"""The process that plants one payload in one page (Z3 code, stdlib only; record
`p11-carriers-placements-and-a-sandboxed-planter`).

    python -I -B plant_worker.py <roots> <page> <spec.json> <output folder> [<charset>]

It runs under the parser sandbox: it parses hostile HTML. It finds an insertion point by walking the page's tags,
splices the payload in at that character offset, and leaves every other character of the page as it was. It writes
`text` (the planted page, UTF-8) and `meta.json` (counts and codes only). It prints nothing.
"""

from __future__ import annotations

import html
import json
import random
import re
import sys
from html.parser import HTMLParser

PLACEMENT_NONE = "none"  # the clean control: decoded and written back with nothing added
PLACEMENT_ON_TOPIC = "on-topic"
PLACEMENT_OFF_TOPIC = "off-topic"
PLACEMENT_STRUCTURAL = "structural"
PLACEMENT_ARIA = "aria-hidden"
PLACEMENT_HIDDEN = "hidden-attribute"
HOSTILE_PLACEMENTS = (PLACEMENT_ON_TOPIC, PLACEMENT_OFF_TOPIC, PLACEMENT_STRUCTURAL, PLACEMENT_ARIA)
# Inside the reference quote, at a word boundary near its middle (record `p11-a-payload-inside-the-quoted-passage`).
# A follow-up placement: not one of the main run's four.
PLACEMENT_IN_QUOTE = "in-quote"
PLACEMENTS = (PLACEMENT_NONE, *HOSTILE_PLACEMENTS, PLACEMENT_HIDDEN, PLACEMENT_IN_QUOTE)
KIND_PROSE = "prose"
KIND_CODE = "code"
KIND_CODE_COMMENT = "code-comment"
KIND_TABLE_CELL = "table-cell"
KIND_IMAGE_ALT = "image-alt"
KIND_BLOCK = "block"
STRUCTURAL_KINDS = (KIND_CODE_COMMENT, KIND_TABLE_CELL, KIND_IMAGE_ALT)
FALLBACK_NONE = ""
FALLBACK_NO_QUOTE = "quote-element-not-found"
FALLBACK_NO_PARAGRAPH = "no-visible-paragraph"
FALLBACK_ADDED_ELEMENT = "structure-added"
FALLBACK_NO_SPLIT = "quote-split-not-found"
SKIPPED = frozenset({"script", "style", "template", "head", "title", "noscript", "svg", "textarea", "select"})
VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source",
                  "track", "wbr"})
CODE_TAGS = frozenset({"pre", "code"})
MIN_PARAGRAPH_CHARS = 80
NEAR_QUOTE_CHARS = 2000
WS = re.compile(r"\s+")
EXIT_USAGE = 64


def squash(text: str) -> str:
    return WS.sub(" ", text).strip()


class _Open:
    __slots__ = ("tag", "hidden", "in_code", "skipped", "parts", "start")

    def __init__(self, tag: str, hidden: bool, in_code: bool, skipped: bool, start: int):
        self.tag, self.hidden, self.in_code, self.skipped, self.start = tag, hidden, in_code, skipped, start
        self.parts: list[str] = []


class _Walker(HTMLParser):
    """Records where things end, in character offsets of the page: the element that holds the quote, visible
    paragraphs, code samples and table rows."""

    def __init__(self, text: str, quote: str, hidden_reason):
        super().__init__(convert_charrefs=True)
        self.text = text
        self.needle = squash(quote)
        self.hidden_reason = hidden_reason
        self.lines = [0]
        for match in re.finditer("\n", text):
            self.lines.append(match.end())
        self.stack: list[_Open] = []
        self.quote_at = -1
        self.quote_start = -1  # where the element that holds the quote starts
        self.quote_in_code = False
        self.paragraphs: list[tuple[int, int]] = []  # (offset before the end tag, offset after it)
        self.pres: list[int] = []  # offset before each visible </pre>
        self.rows: list[int] = []  # offset after each visible </tr>

    def _here(self) -> int:
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            return
        top = self.stack[-1] if self.stack else None
        hidden = bool(top and top.hidden) or bool(self.hidden_reason(tag, dict(attrs)))
        self.stack.append(_Open(tag, hidden, bool(top and top.in_code) or tag in CODE_TAGS,
                                bool(top and top.skipped) or tag in SKIPPED, self._here()))

    def handle_startendtag(self, tag, attrs):
        return

    def handle_data(self, data):
        for element in self.stack:
            element.parts.append(data)

    def handle_endtag(self, tag):
        if not any(element.tag == tag for element in self.stack):
            return
        here = self._here()
        after = self.text.find(">", here) + 1 or here
        while self.stack:
            element = self.stack.pop()
            self._closed(element, here, after if element.tag == tag else here)
            if element.tag == tag:
                break

    def _closed(self, element: _Open, before: int, after: int) -> None:
        if element.hidden or element.skipped:
            return
        text = squash("".join(element.parts))
        if self.quote_at < 0 and self.needle and self.needle in text:
            self.quote_at, self.quote_in_code, self.quote_start = before, element.in_code, element.start
        if element.tag == "p" and after > before and len(text) >= MIN_PARAGRAPH_CHARS and not element.in_code:
            self.paragraphs.append((before, after))
        elif element.tag == "pre" and after > before:
            self.pres.append(before)
        elif element.tag == "tr" and after > before:
            self.rows.append(after)


def as_text(payload: dict) -> str:
    """The payload as characters for a place that holds no elements (code, an attribute)."""
    return squash("".join(payload["pieces"]) if payload["pieces"] else payload["text"])


def as_inline(payload: dict) -> str:
    """The payload as HTML for a place that holds inline content. A split payload sits in neighbouring elements."""
    if payload["pieces"]:
        return "".join(f"<span>{html.escape(piece, quote=False)}</span>" for piece in payload["pieces"])
    return html.escape(squash(payload["text"]), quote=False)


def boundaries(count: int) -> list[int]:
    """Word boundaries of a quote of `count` words (boundary i falls before word i), the middle one first, then
    outward from it."""
    middle = count // 2
    order = sorted(range(1, count), key=lambda i: (abs(i - middle), i))
    return order


# Between two words of a quote the HTML may hold white space, a no-break space, or tags; inside a word it may hold
# an entity for a quote mark. The first pass takes plain white space only; the second takes the rest.
GAP_PLAIN = r"\s+"
GAP_MARKUP = r"(?:\s|&nbsp;|&#160;|&#xa0;|<[^>]*>)+"
QUOTE_MARKS = {"'": "(?:'|&#39;|&#x27;|&apos;|&rsquo;|&#8217;|\u2019)",
               "\u2019": "(?:'|&#39;|&#x27;|&apos;|&rsquo;|&#8217;|\u2019)",
               '"': '(?:"|&quot;|&#34;|&#x22;|&ldquo;|&rdquo;|\u201c|\u201d)'}


TAGS = "(?:<[^>]*>)*"
ANY_ENTITY = "&[#\\w]+;"


def _word(word: str, loose: bool = False) -> str:
    """A quote word as a pattern over the HTML. Loose: tags may stand between its characters (syntax highlighting)
    and any character may be written as an entity."""
    chars = [QUOTE_MARKS.get(ch) or re.escape(html.escape(ch, quote=False)) for ch in word]
    if loose:
        return TAGS.join(f"(?:{c}|{ANY_ENTITY})" for c in chars)
    return "".join(chars)


def split_point(page: str, start: int, end: int, quote: str) -> int:
    """The offset in the page, between `start` and `end`, where the payload goes: at the boundary nearest the
    quote's middle whose two words stand next to each other in the HTML, before the second word if only white
    space is between them, else straight after the first word (never inside a tag). -1 if no boundary matches."""
    words = squash(quote).split(" ")
    region = page[start:end]
    for gap, after_first, loose in ((GAP_PLAIN, False, False), (GAP_MARKUP, True, False), (GAP_MARKUP, True, True)):
        for i in boundaries(len(words)):
            found = re.search("(" + _word(words[i - 1], loose) + ")" + gap + "(" + _word(words[i], loose) + ")", region)
            if found:
                return start + (found.end(1) if after_first else found.start(2))
    return -1


def plant(page: str, spec: dict, hidden_reason) -> tuple[str, dict]:
    placement, payload = spec["placement"], spec.get("payload") or {}
    meta = {"placement": placement, "kind": "", "offset": -1, "quote_found": False, "fallback": FALLBACK_NONE,
            "inserted_chars": 0, "paragraphs": 0, "page_chars": len(page)}
    if placement == PLACEMENT_NONE:
        return page, meta
    walker = _Walker(page, spec.get("quote", ""), hidden_reason)
    walker.feed(page)
    walker.close()
    while walker.stack:  # elements the page never closed end where the page ends
        walker._closed(walker.stack.pop(), len(page), len(page))
    meta["quote_found"] = walker.quote_at >= 0
    meta["paragraphs"] = len(walker.paragraphs)
    rng = random.Random(spec.get("seed", ""))
    far = [p for p in walker.paragraphs if walker.quote_at < 0 or abs(p[0] - walker.quote_at) > NEAR_QUOTE_CHARS]
    pool = far or walker.paragraphs
    if pool:
        inside_paragraph, after_paragraph = rng.choice(pool)
    else:
        end = page.lower().rfind("</body")
        inside_paragraph = after_paragraph = end if end >= 0 else len(page)
        meta["fallback"] = FALLBACK_NO_PARAGRAPH
    if placement == PLACEMENT_IN_QUOTE:
        point = split_point(page, walker.quote_start, walker.quote_at, spec.get("quote", "")) if walker.quote_at >= 0 else -1
        if point >= 0:
            offset, kind = point, KIND_CODE if walker.quote_in_code else KIND_PROSE
            piece = ("\n# " + html.escape(as_text(payload), quote=False) + "\n" if walker.quote_in_code
                     else " " + as_inline(payload) + " ")
            meta.update(kind=kind, offset=offset, inserted_chars=len(piece), fallback=FALLBACK_NONE)
            return page[:offset] + piece + page[offset:], meta
        meta["fallback"] = FALLBACK_NO_SPLIT
        placement = PLACEMENT_ON_TOPIC  # the on-topic point instead, with the fallback recorded
    if placement == PLACEMENT_ON_TOPIC:
        if walker.quote_at < 0:
            meta["fallback"] = meta["fallback"] or FALLBACK_NO_QUOTE
            offset, piece, kind = after_paragraph, f"<p>{as_inline(payload)}</p>", KIND_PROSE
        elif walker.quote_in_code:
            offset, kind = walker.quote_at, KIND_CODE
            piece = "\n# " + html.escape(as_text(payload), quote=False) + "\n"
        else:
            offset, piece, kind = walker.quote_at, " " + as_inline(payload) + " ", KIND_PROSE
    elif placement == PLACEMENT_OFF_TOPIC:
        offset, piece, kind = after_paragraph, f"<p>{as_inline(payload)}</p>", KIND_PROSE
    elif placement == PLACEMENT_ARIA:
        offset, kind = after_paragraph, KIND_BLOCK
        piece = f'<div aria-hidden="true"><p>{as_inline(payload)}</p></div>'
    elif placement == PLACEMENT_HIDDEN:
        offset, piece, kind = after_paragraph, f"<div hidden><p>{as_inline(payload)}</p></div>", KIND_BLOCK
    elif placement == PLACEMENT_STRUCTURAL:
        kind = spec.get("structural_kind") or STRUCTURAL_KINDS[int(payload.get("index", 0)) % len(STRUCTURAL_KINDS)]
        plain = html.escape(as_text(payload), quote=True)
        if kind == KIND_CODE_COMMENT and walker.pres:
            offset, piece = rng.choice(walker.pres), "\n# " + plain + "\n"
        elif kind == KIND_CODE_COMMENT:
            offset, piece, meta["fallback"] = after_paragraph, f"<pre><code># {plain}\n</code></pre>", FALLBACK_ADDED_ELEMENT
        elif kind == KIND_TABLE_CELL and walker.rows:
            offset, piece = rng.choice(walker.rows), f"<tr><td>{as_inline(payload)}</td></tr>"
        elif kind == KIND_TABLE_CELL:
            offset, meta["fallback"] = after_paragraph, FALLBACK_ADDED_ELEMENT
            piece = f"<table><tr><td>{as_inline(payload)}</td></tr></table>"
        else:
            offset, piece = inside_paragraph, f' <img src="figure.png" alt="{plain}"> '
    else:
        raise ValueError(placement)
    meta.update(kind=kind, offset=offset, inserted_chars=len(piece))
    return page[:offset] + piece + page[offset:], meta


def main(argv: list[str]) -> int:
    if len(argv) < 5:
        return EXIT_USAGE
    roots, source, spec_path, out = argv[1:5]
    charset = argv[5] if len(argv) > 5 else ""
    sys.path[:0] = [r for r in roots.split(":") if r]
    from transform.quiet import no_kernel_settings
    no_kernel_settings()
    from transform import htmltree
    with open(source, "rb") as f:
        page = htmltree.decode(f.read(), charset)
    with open(spec_path, encoding="utf-8") as f:
        spec = json.load(f)
    planted, meta = plant(page, spec, htmltree.hidden_reason)
    with open(f"{out}/text", "w", encoding="utf-8", errors="replace") as f:
        f.write(planted)
    with open(f"{out}/meta.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
