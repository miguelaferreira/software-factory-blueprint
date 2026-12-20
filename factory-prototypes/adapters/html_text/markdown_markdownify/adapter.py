"""Markdown baseline (RM; record `p10-inert-transforms-and-the-markdown-baseline`, point 3).

A plain HTML-to-Markdown conversion of the whole body with `markdownify`, as a stand-in for what agents' own fetch
tools return today. Nothing is removed except `script`, `style` and `template` bodies. No normalisation: this is the
baseline, not a factory delivery. Z3 code: runs only inside the parser sandbox.
"""

from __future__ import annotations

from importlib.metadata import version

from adapters.html_text.interface import Transformed
from transform import htmltree as ht

NOT_CONTENT = ("script", "style", "template")


class MarkdownMarkdownify:
    name = "markdown-markdownify"

    def __init__(self):
        self.version = f"markdownify {version('markdownify')}, beautifulsoup4 {version('beautifulsoup4')}"

    def transform(self, html: bytes, base_url: str, declared_charset: str = "") -> Transformed:
        from bs4 import BeautifulSoup
        from markdownify import markdownify

        soup = BeautifulSoup(ht.decode(html, declared_charset), "html.parser")
        for element in soup.find_all(NOT_CONTENT):
            element.decompose()
        body = soup.body or soup
        text = markdownify(str(body), heading_style="ATX")
        return Transformed(text, {"chars": len(text)})
