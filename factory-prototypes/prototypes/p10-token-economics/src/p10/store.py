"""An append-only keyed store for run results, so every metered unit runs once and a run can be resumed."""

from __future__ import annotations

import json
import threading
from pathlib import Path


class Records:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._items: dict[str, dict] = {}
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                if line.strip():
                    item = json.loads(line)
                    self._items[item["key"]] = item["value"]

    def get(self, key: str) -> dict:
        """The stored value, or an empty dict when there is none (stored values are never empty)."""
        with self._lock:
            return self._items.get(key, {})

    def put(self, key: str, value: dict) -> dict:
        with self._lock:
            self._items[key] = value
            with self.path.open("a") as f:
                f.write(json.dumps({"key": key, "value": value}, ensure_ascii=True) + "\n")
        return value

    def items(self) -> dict[str, dict]:
        with self._lock:
            return dict(self._items)
