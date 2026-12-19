"""A candidate release tree from the factory checkout (0064 point 1). Z1 only: it reads the working tree.

`store/` is a gate store folder, `runner/` is every file the gate-set version hashes, `extra/` is the rest of a factory
release (the cell image's recipe and locks, the agent adapters, the control plane, the operator's host scripts), and
`host-tools.json` is the host's git and Python (0035). The prototype's `gate-store/` folder is only ever the source of
a proposal: nothing installs from it.
"""

from __future__ import annotations

import json
from pathlib import Path

from p14.store import ROOT, SOURCE_STORE, host_tools_bytes, runner_files
from p18 import release

REPLAY_TREE_ENV = "FACTORY_REPLAY_TREE"  # a corpus replay: the folder of the candidate release tree to run under (0067 point 6)
EXTRA_GLOBS = ("shared/cell/**/*", "adapters/agent/**/*.py", "adapters/sandbox/**/*.py", "shared/factory/*.py",
               "shared/factory/*.json", "host/**/*")
SKIP_PARTS = ("__pycache__", ".DS_Store")


def tree(store_dir: Path = SOURCE_STORE, code_root: Path = ROOT, revokes: list[str] | None = None) -> dict[str, bytes]:
    files = {release.STORE + p.relative_to(store_dir).as_posix(): p.read_bytes() for p in sorted(store_dir.rglob("*"))
             if p.is_file() and not p.is_symlink()}
    runner = {p.relative_to(code_root).as_posix(): p.read_bytes() for p in runner_files(code_root) if p.is_file()}
    files |= {release.RUNNER + name: data for name, data in runner.items()}
    for pattern in EXTRA_GLOBS:
        for path in sorted(code_root.glob(pattern)):
            name = path.relative_to(code_root).as_posix()
            if path.is_file() and not path.is_symlink() and name not in runner and not set(path.parts) & set(SKIP_PARTS):
                files[release.EXTRA + name] = path.read_bytes()
    files[release.HOST_TOOLS] = host_tools_bytes()
    files[release.IMAGES] = b"{}\n"  # image digests per runtime, once a build records them; the recipes and locks are files above
    if revokes:
        files[release.REVOKES] = (json.dumps(sorted(revokes)) + "\n").encode()
    return files


def canonical_sha(data: bytes) -> str:
    import hashlib
    return hashlib.sha256(data).hexdigest()


def store_of(tree_files: dict[str, bytes]) -> dict[str, bytes]:
    return {name[len(release.STORE):]: data for name, data in tree_files.items() if name.startswith(release.STORE)}


def write_tree(files: dict[str, bytes], folder: Path) -> Path:
    for name, data in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return folder


def read_tree(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}
