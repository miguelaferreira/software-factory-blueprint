"""A candidate release tree from the factory checkout (0089 point 1). Z1 only: it reads the working tree.

`store/` is a gate store folder, `runner/` is every file the gate-set version hashes, `extra/` is the rest of a factory
release (the cell image's recipe and locks, the agent adapters, the control plane, the operator's host scripts), and
`host-tools.json` is the host's git and Python (0035). The prototype's `gate-store/` folder is only ever the source of
a proposal: nothing installs from it.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from p14.store import ROOT, SOURCE_STORE, host_tools_bytes, runner_files
from p18 import release

# 0100: what a copy of the factory for a replay leaves behind. Version control, the virtual environment, local state
# and the signed records are not what a release holds and are not what a test of the candidate reads.
NOT_COPIED = (".git", ".venv", ".factory", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".DS_Store", "node_modules")
MEASUREMENTS = ("docs", "measurements")
# The rest of a release: P1's containment. `shared/stub_agent` is here because the cell image is built with it
# (orchestrator.image_inputs), so every input of that image is in a release (0103 point 4).
EXTRA_GLOBS = ("shared/cell/**/*", "shared/stub_agent/*.py", "adapters/agent/**/*.py", "adapters/sandbox/**/*.py", "shared/factory/*.py",
               "shared/factory/*.json", "host/**/*")
SKIP_PARTS = ("__pycache__", ".DS_Store")


def tree(store_dir: Path = SOURCE_STORE, code_root: Path = ROOT, revokes: list[str] | None = None) -> dict[str, bytes]:
    files = {release.STORE + p.relative_to(store_dir).as_posix(): p.read_bytes() for p in sorted(store_dir.rglob("*"))
             if p.is_file() and not p.is_symlink()}
    runner = {p.relative_to(code_root).as_posix(): p.read_bytes() for p in runner_files(code_root) if p.is_file()}
    files |= {release.RUNNER + name: data for name, data in runner.items()}
    files |= extra_files(code_root, set(runner))
    files[release.HOST_TOOLS] = host_tools_bytes()
    files[release.IMAGES] = b"{}\n"  # image digests per runtime, once a build records them; the recipes and locks are files above
    if revokes:
        files[release.REVOKES] = (json.dumps(sorted(revokes)) + "\n").encode()
    return files


def extra_files(code_root: Path = ROOT, runner: set[str] | None = None) -> dict[str, bytes]:
    """The `extra/` part of the tree a checkout gives: every file the globs name that the runner part does not hold."""
    if runner is None:
        runner = {p.relative_to(code_root).as_posix() for p in runner_files(code_root)}
    files = {}
    for pattern in EXTRA_GLOBS:
        for path in sorted(code_root.glob(pattern)):
            name = path.relative_to(code_root).as_posix()
            if path.is_file() and not path.is_symlink() and name not in runner and not set(path.parts) & set(SKIP_PARTS):
                files[release.EXTRA + name] = path.read_bytes()
    return files


def extra_version(code_root: Path = ROOT) -> str:
    """`release.extra_version` of the checkout as it is now."""
    import hashlib
    return release.extra_version({name: hashlib.sha256(data).hexdigest() for name, data in extra_files(code_root).items()})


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


def tree_of(root: Path) -> dict[str, bytes]:
    """The release tree a factory folder gives: `tree()` for a folder that is not this checkout."""
    return tree(root / SOURCE_STORE.relative_to(ROOT), root)


def _place(root: Path, name: str) -> Path:
    """Where a release tree's file sits in a factory folder."""
    if name.startswith(release.STORE):
        return root / SOURCE_STORE.relative_to(ROOT) / name[len(release.STORE):]
    return root / name[len(release.RUNNER if name.startswith(release.RUNNER) else release.EXTRA):]


def same_files(root: Path, candidate: dict[str, bytes]) -> list[str]:
    """The files in which the tree a factory folder gives differs from `candidate` ([] if none). `revokes.json` is a
    statement in a release, not a file of the factory, so it is not compared."""
    held = tree_of(root)
    return sorted(name for name in (set(held) | set(candidate)) - {release.REVOKES} if held.get(name) != candidate.get(name))


def checkout_of(candidate: dict[str, bytes], destination: Path, source: Path = ROOT) -> Path:
    """A copy of the factory folder `source` in which every file a release holds is the candidate's (0100 point 1):
    what a corpus replay runs in, so that the code, the image recipes and the harness under test are the candidate's.
    A file the copy has and the candidate has not is removed. A file both have keeps its mode: a release holds bytes."""
    def left_out(folder: str, names: list[str]) -> set[str]:
        skipped = {name for name in names if name in NOT_COPIED}
        return skipped | ({MEASUREMENTS[1]} if Path(folder) == source / MEASUREMENTS[0] else set())
    shutil.copytree(source, destination, ignore=left_out, symlinks=True)
    files = {name: data for name, data in candidate.items() if name.startswith((release.STORE, release.RUNNER, release.EXTRA))}
    for name in set(tree_of(destination)) - set(files) - set(release.TOP_LEVEL):
        _place(destination, name).unlink()
    for name, data in files.items():
        path = _place(destination, name)
        if not path.is_file() or path.read_bytes() != data:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    return destination
