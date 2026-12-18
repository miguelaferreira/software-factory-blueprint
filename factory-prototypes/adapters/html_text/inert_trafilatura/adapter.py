"""Third-party inert transform (R1; record `p10-inert-transforms-and-the-markdown-baseline`, point 5).

`trafilatura.extract` with its defaults plus tables and links, then the factory's link handles and Unicode normaliser.
`raw=True` skips the handles and the normaliser, to show what the extractor does alone on the fixtures. Z3 code: runs
only inside the parser sandbox.
"""

from __future__ import annotations

import re
from importlib.metadata import version
from urllib.parse import urljoin, urlsplit

from adapters.html_text.interface import Transformed
from transform import htmltree as ht
from transform.normalise import normalise

MARKDOWN_LINK = re.compile(r"(?<!!)\[([^\]\n]{0,400})\]\(([^)\s]{1,2000})\)")
LINK_SCHEMES = ("http", "https")
MAX_LINKS = 5000


class InertTrafilatura:
    def __init__(self, raw: bool = False):
        self.raw = raw
        self.name = "inert-trafilatura" + ("-raw" if raw else "")
        self.version = f"trafilatura {version('trafilatura')}, lxml {version('lxml')}"

    def transform(self, html: bytes, base_url: str, declared_charset: str = "") -> Transformed:
        import trafilatura

        extracted = trafilatura.extract(ht.decode(html, declared_charset), url=base_url or None,
                                        output_format="markdown", include_tables=True, include_links=True,
                                        include_comments=False, with_metadata=False) or ""
        if self.raw:
            return Transformed(extracted, {"chars": len(extracted), "extracted": bool(extracted)})
        links: dict[str, str] = {}
        ids: dict[str, str] = {}

        def handle(match: re.Match) -> str:
            text, href = match.group(1), match.group(2)
            url = urljoin(base_url, href)
            if href.startswith("#") or urlsplit(url).scheme not in LINK_SCHEMES or len(ids) >= MAX_LINKS:
                return text
            if url not in ids:
                ids[url] = f"L{len(ids) + 1}"
                links[ids[url]] = url
            return f"{text} [{ids[url]}]" if text.strip() else ""

        text, unicode_meta = normalise(MARKDOWN_LINK.sub(handle, extracted))
        return Transformed(text, {"chars": len(text), "extracted": bool(extracted), "links": links,
                                  "unicode": unicode_meta})
