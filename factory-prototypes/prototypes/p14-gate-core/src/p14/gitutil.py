"""git, hardened, and the one place a patch is applied.

A patch is applied to the index of a scratch object store, never to a working tree: `git apply
--cached` writes no file, so no path in the patch can reach the host's file system, and git itself
refuses a path beyond a symlink or into `.git`. What the patch does is then read from the trees:
the entries that differ between the base tree and the result, with renames and copies switched off,
so a renamed file shows as the delete and the add that it is.

Nothing in the environment or in any repository can configure these git calls: no system or global
configuration, no hooks, no external diff, text conversion or filters.
"""

from __future__ import annotations

import io
import os
import subprocess
import tarfile
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

GIT_TIMEOUT_S = 60
ZERO = "0" * 40
HARDENING = ["-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "core.attributesFile=/dev/null",
             "-c", "core.protectHFS=true", "-c", "core.protectNTFS=true",
             "-c", "advice.detachedHead=false"]
NO_EXT_DIFF = "--no-ext-diff"  # every diff the helper makes says so itself: `-c diff.external=` made `git diff` fail
MODE_FILE, MODE_EXEC, MODE_LINK, MODE_SUBMODULE = "100644", "100755", "120000", "160000"
MODE_NONE = "000000"


class GitError(RuntimeError):
    pass


def clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"), "HOME": "/nonexistent",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_TERMINAL_PROMPT": "0", "GIT_ATTR_NOSYSTEM": "1", "LC_ALL": "C"}
    return env | (extra or {})


def git(args: list[str], *, env: dict[str, str] | None = None, input: bytes | None = None, cwd: Path | None = None,
        check: bool = True, timeout: float = GIT_TIMEOUT_S) -> subprocess.CompletedProcess:
    proc = subprocess.run(["git", *HARDENING, *args], input=input, capture_output=True, cwd=cwd, timeout=timeout,
                          env=clean_env(env))
    if check and proc.returncode != 0:
        raise GitError(f"git {' '.join(args[:3])} failed ({proc.returncode}): {proc.stderr.decode(errors='replace')[:500]}")
    return proc


@dataclass(frozen=True)
class Entry:
    """One path whose entry differs between the base tree and the result."""

    status: str
    old_mode: str
    new_mode: str
    old_sha: str
    new_sha: str
    path: bytes


@dataclass
class Scratch:
    """A temporary object store in front of the gate repository, and an index in it."""

    repo: Path
    work: Path

    @property
    def env(self) -> dict[str, str]:
        return {"GIT_DIR": str(self.repo), "GIT_OBJECT_DIRECTORY": str(self.work / "objects"),
                "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(self.repo / "objects"),
                "GIT_INDEX_FILE": str(self.work / "index")}

    def git(self, args: list[str], **kw) -> subprocess.CompletedProcess:
        return git(args, env=self.env | kw.pop("env", {}), **kw)

    def tree_of(self, commit: str) -> str:
        return self.git(["rev-parse", "--verify", f"{commit}^{{tree}}"]).stdout.decode().strip()

    def apply(self, base: str, patch: bytes) -> str:
        """The tree that results from the patch on the base commit. Raises GitError if it does not apply."""
        self.git(["read-tree", base])
        self.git(["apply", "--cached", "--whitespace=nowarn", "-"], input=patch)
        return self.git(["write-tree"]).stdout.decode().strip()

    def entries(self, base_tree: str, new_tree: str) -> list[Entry]:
        raw = self.git(["diff-tree", "-r", "-z", "--raw", "--no-renames", NO_EXT_DIFF, "--full-index", base_tree, new_tree]).stdout
        parts = raw.split(b"\0")
        entries = []
        for meta, path in zip(parts[0::2], parts[1::2]):
            old_mode, new_mode, old_sha, new_sha, status = meta.lstrip(b":").decode().split()
            entries.append(Entry(status[0], old_mode, new_mode, old_sha, new_sha, path))
        return entries

    def numstat(self, base_tree: str, new_tree: str) -> dict[bytes, tuple[int, int]]:
        raw = self.git(["diff-tree", "-r", "-z", "--numstat", "--no-renames", NO_EXT_DIFF, base_tree, new_tree]).stdout
        stats = {}
        for item in raw.split(b"\0"):
            if item.count(b"\t") >= 2:
                added, deleted, path = item.split(b"\t", 2)
                stats[path] = (0, 0) if added == b"-" else (int(added), int(deleted))
        return stats

    def paths(self, tree: str) -> list[bytes]:
        return [p for p in self.git(["ls-tree", "-r", "-z", "--name-only", tree]).stdout.split(b"\0") if p]

    def blob(self, sha: str) -> bytes:
        return b"" if sha == ZERO else self.git(["cat-file", "blob", sha]).stdout

    def export(self, tree: str, destination: Path) -> None:
        """The tree as files, exactly (no attributes, no filters). tarfile's data filter refuses
        absolute paths, links that leave the directory and special files."""
        data = self.git(["archive", "--format=tar", tree]).stdout
        destination.mkdir(parents=True, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(destination, filter="data")


@contextmanager
def scratch(repo: Path):
    with tempfile.TemporaryDirectory(prefix="gate-scratch-") as tmp:
        work = Path(tmp)
        (work / "objects").mkdir()
        yield Scratch(repo, work)
