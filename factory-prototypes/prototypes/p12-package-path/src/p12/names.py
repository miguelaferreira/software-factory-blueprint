"""The local copy of a registry's name list (Z1; 0140). A name that isn't in it never causes an outside request.

One name per line, sorted as bytes, searched in place: npm's list has millions of names and a set of them would take
hundreds of megabytes in the broker's process.
"""

from __future__ import annotations

import hashlib
import json
import mmap
from collections.abc import Iterable
from pathlib import Path


class NameList:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.record = json.loads(self.path.with_suffix(".json").read_text())
        self._file = self.path.open("rb")
        size = self.path.stat().st_size
        self._map = mmap.mmap(self._file.fileno(), 0, access=mmap.ACCESS_READ) if size else b""

    def __len__(self) -> int:
        return self.record["count"]

    def __contains__(self, name: str) -> bool:
        wanted, data = name.encode(), self._map
        low, high = 0, len(data)
        while low < high:
            middle = (low + high) // 2
            start = data.rfind(b"\n", low, middle) + 1 or low
            end = data.find(b"\n", start)
            line = data[start:end]
            if line == wanted:
                return True
            if line < wanted:
                low = end + 1
            else:
                high = start
        return False

    def close(self) -> None:
        if isinstance(self._map, mmap.mmap):
            self._map.close()
        self._file.close()


def write_names(names: Iterable[str], path: Path, date: str) -> NameList:
    lines = sorted({n.encode() for n in names if n and "\n" not in n})
    data = b"".join(line + b"\n" for line in lines)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_bytes(data)
    part.replace(path)  # a reader has the old file or the new one, never half of one
    path.with_suffix(".json").write_text(json.dumps(
        {"date": date, "count": len(lines), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}, sort_keys=True))
    return NameList(path)
