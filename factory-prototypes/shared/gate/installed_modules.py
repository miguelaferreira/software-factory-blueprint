"""The top-level module names of every distribution installed in the gate image's tool environment (0039).

Run in the image at build time or by `p14.gatelock`; prints a sorted JSON list. G0 treats each name as one a candidate
may not define at the top of an import root: a worker's `yaml.py` would be imported in place of PyYAML. Stdlib only.
"""

import importlib.metadata
import json


def top_level(dist: importlib.metadata.Distribution) -> set[str]:
    listed = dist.read_text("top_level.txt")
    if listed:
        return set(listed.split())
    names = set()
    for path in dist.files or []:
        first = path.parts[0]
        if first.endswith((".dist-info", ".egg-info", ".data")) or first in ("__pycache__", ".."):
            continue
        names.add(first.split(".")[0])
    return names


def main() -> None:
    names: set[str] = set()
    for dist in importlib.metadata.distributions():
        names |= top_level(dist)
    print(json.dumps(sorted(n for n in names if n and n != "__pycache__")))


if __name__ == "__main__":
    main()
