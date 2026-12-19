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

import hashlib
import os
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

GIT_TIMEOUT_S = 60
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

    def zero(self) -> str:
        """git's id for "no object" in this repository: as long as its object format's hashes."""
        form = self.git(["rev-parse", "--show-object-format"], check=False).stdout.decode().strip()
        return "0" * (64 if form == "sha256" else 40)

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
        return b"" if set(sha) == {"0"} else self.git(["cat-file", "blob", sha]).stdout  # git's "no object", of either length

    def listing(self, tree: str) -> list[tuple[str, str, str, bytes]]:
        """(mode, type, sha, path) of every entry below the tree, as `ls-tree -r` says it."""
        out = []
        for item in self.git(["ls-tree", "-r", "-z", "--full-tree", tree]).stdout.split(b"\0"):
            if item:
                meta, path = item.split(b"\t", 1)
                mode, kind, sha = meta.decode().split()
                out.append((mode, kind, sha, path))
        return out

    def export(self, tree: str, destination: Path) -> None:
        """The tree as files, exactly (0037). Not `git archive`, which honours `export-ignore` and `export-subst` from
        the .gitattributes in the tree it exports: a base that marks its tests `export-ignore` would be gated without
        them. Each blob is written as `ls-tree` lists it; submodule entries are not files and are skipped.
        `verify_export` checks the result against the same listing."""
        entries = [e for e in self.listing(tree) if e[1] == "blob"]
        blobs = self.git(["cat-file", "--batch"], input=b"".join(sha.encode() + b"\n" for _m, _t, sha, _p in entries)).stdout
        destination.mkdir(parents=True, exist_ok=True)
        root, offset = destination.resolve(), 0
        for mode, _kind, sha, raw in entries:
            header, _, _rest = blobs[offset:].partition(b"\n")
            size = int(header.split()[2])
            data = blobs[offset + len(header) + 1:offset + len(header) + 1 + size]
            offset += len(header) + 1 + size + 1
            target = destination / raw.decode("utf-8")
            if root not in target.resolve().parents:
                raise GitError(f"path {raw!r} leaves the export directory")
            target.parent.mkdir(parents=True, exist_ok=True)
            if mode == MODE_LINK:
                os.symlink(data.decode("utf-8"), target)
            else:
                target.write_bytes(data)
                target.chmod(0o755 if mode == MODE_EXEC else 0o644)

    def verify_export(self, tree: str, destination: Path) -> list[str]:
        """What differs between the files under `destination` and the tree: a missing or extra file, a blob whose
        hash is not the tree's, a link with another target, an executable bit that is not the tree's. Empty if equal."""
        wanted = {raw.decode("utf-8"): (mode, sha) for mode, kind, sha, raw in self.listing(tree) if kind == "blob"}
        found: dict[str, tuple[str, str]] = {}
        for folder, _dirs, names in os.walk(destination):
            for name in names:
                path = Path(folder) / name
                relative = path.relative_to(destination).as_posix()
                if path.is_symlink():
                    data, mode = os.readlink(path).encode(), MODE_LINK
                else:
                    data = path.read_bytes()
                    mode = MODE_EXEC if path.stat().st_mode & 0o111 else MODE_FILE
                found[relative] = (mode, hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest())
        problems = [f"missing: {n}" for n in sorted(wanted.keys() - found.keys())]
        problems += [f"extra: {n}" for n in sorted(found.keys() - wanted.keys())]
        for name in sorted(wanted.keys() & found.keys()):
            if wanted[name][1] != found[name][1]:
                problems.append(f"content differs: {name}")
            elif wanted[name][0] != found[name][0]:
                problems.append(f"mode differs: {name}")
        return problems


@contextmanager
def scratch(repo: Path):
    with tempfile.TemporaryDirectory(prefix="gate-scratch-") as tmp:
        work = Path(tmp)
        (work / "objects").mkdir()
        yield Scratch(repo, work)
