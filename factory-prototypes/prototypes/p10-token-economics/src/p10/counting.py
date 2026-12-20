"""Token counting (record `p10-token-counting-by-the-provider-endpoint`).

The provider's counting endpoint, through the gateway, cached by content hash and model. A count is the content's
own tokens: the count of a one-character message is taken once per model and subtracted.
"""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from pathlib import Path

from factory import events as ev
from factory.ledger import Ledger
from p10.client import MODEL_SONNET, GatewayClient

METHOD = "provider-count-tokens"
MAX_BYTES = 3 * 1024 * 1024
TOO_LARGE = "too-large-to-count"
UNAVAILABLE = "gateway-unavailable"
BASELINE_TEXT = "x"
CHARS_PER_TOKEN_NAIVE = 4  # reported beside the real count to show how wrong it is
RUN = "p10"


@dataclass(frozen=True)
class Count:
    """A token count, or the reason there is none. Never an estimate."""

    tokens: int = 0
    known: bool = False
    reason: str = ""


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


class TokenCounter:
    def __init__(self, client: GatewayClient | None, cache_path: Path, ledger: Ledger | None = None):
        self.client = client
        self.path = Path(cache_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.ledger = ledger
        self._lock = threading.Lock()
        self._raw: dict[tuple[str, str], int] = {}
        self.requests = 0
        self.hits = 0
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                if line.strip():
                    item = json.loads(line)
                    self._raw[(item["sha256"], item["model"])] = item["raw"]

    def _raw_count(self, text: str, model: str) -> int:
        key = (content_hash(text), model)
        with self._lock:
            if key in self._raw:
                self.hits += 1
                return self._raw[key]
        if self.client is None:
            raise RuntimeError(UNAVAILABLE)
        raw = self.client.count_tokens(model, text)
        with self._lock:
            self.requests += 1
            self._raw[key] = raw
            with self.path.open("a") as f:
                f.write(json.dumps({"sha256": key[0], "model": model, "raw": raw}) + "\n")
        if self.ledger is not None:
            self.ledger.append(run=RUN, source=ev.SOURCE_P10, kind=ev.KIND_TOKEN_COUNT, sha256=key[0], model=model,
                               raw=raw)
        return raw

    def baseline(self, model: str) -> int:
        return self._raw_count(BASELINE_TEXT, model)

    def count(self, text: str, model: str = MODEL_SONNET) -> Count:
        """The content's own tokens. `known` is False when the content is too large to count, or the gateway is not
        there and the count is not cached; the reason says which. Never an estimate."""
        if not text:
            return Count(0, True)
        if len(text.encode("utf-8", "replace")) > MAX_BYTES:
            return Count(reason=TOO_LARGE)
        try:
            return Count(max(self._raw_count(text, model) - self.baseline(model) + 1, 0), True)
        except (RuntimeError, OSError):
            return Count(reason=UNAVAILABLE)

    @staticmethod
    def naive(text: str) -> int:
        return len(text) // CHARS_PER_TOKEN_NAIVE
