"""HTML-to-text contract (capability: pipeline stage 6, the transform; record
`p10-inert-transforms-and-the-markdown-baseline`).

An adapter turns the bytes of one fetched page into text plus a small `meta` of counts and short strings. Adapters
are Z3 code: they parse hostile bytes and run only inside a parser sandbox (`adapters/parser_sandbox`). Nothing in Z1
imports an adapter module; Z1 knows them by name through `shared/transform/worker.py`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class Transformed:
    text: str
    meta: dict = field(default_factory=dict)


class HtmlToText(Protocol):
    name: str
    version: str

    def transform(self, html: bytes, base_url: str, declared_charset: str = "") -> Transformed:
        """Text for `html`. Deterministic. Never touches the network or the file system."""
        ...
