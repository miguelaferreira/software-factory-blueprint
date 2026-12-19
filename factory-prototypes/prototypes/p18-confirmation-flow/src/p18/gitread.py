"""Read a bare repository with a hardened git: commits, trees, blobs and commit signatures (stdlib only).

The hooks and Z1 both read the factory state repository through this module. Nothing in the environment or in the
repository configures these calls. Inside a pre-receive hook the incoming objects sit in a quarantine directory, so the
variables git sets for that are passed through.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

GIT_TIMEOUT_S = 120
KEEP = ("GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_QUARANTINE_PATH")
HARDENING = ["-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "core.attributesFile=/dev/null"]
MODE_FILE = "100644"


WRITER_PRINCIPAL = "state@factory"  # the name a state writer's key is listed under; the same string as writer.STATE_PRINCIPAL


class GitReadError(RuntimeError):
    pass


def is_zero(object_id: str) -> bool:
    """Whether this is git's id for "no object". Its length is the object format's (40 for SHA-1, 64 for SHA-256), so
    it is recognised by what it is made of, not by a length written here (0080 point 3)."""
    return bool(object_id) and set(object_id) == {"0"}


def _text(raw: bytes) -> str:
    """A path as text. One that is not UTF-8 is a read error, so a reader reports a state that does not verify
    instead of stopping on a decoding error (0080 point 5)."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise GitReadError(f"{raw!r}: a path that is not UTF-8") from exc


def clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"), "HOME": "/nonexistent",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_TERMINAL_PROMPT": "0", "GIT_ATTR_NOSYSTEM": "1", "LC_ALL": "C", "TZ": "UTC"}
    return env | (extra or {})


@dataclass
class Repo:
    git_dir: Path
    quarantine: bool = False  # inside this repository's own pre-receive hook: read the incoming objects too
    _blobs: dict[str, bytes] = field(default_factory=dict, repr=False)
    _sha256: dict[str, str] = field(default_factory=dict, repr=False)
    _trees: dict[str, dict[str, str]] = field(default_factory=dict, repr=False)

    def git(self, args: list[str], *, input: bytes | None = None, check: bool = True, flags: list[str] | None = None,
            env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        passed = {k: os.environ[k] for k in KEEP if k in os.environ} if self.quarantine else {}
        proc = subprocess.run(["git", *HARDENING, *(flags or []), *args], input=input, capture_output=True, timeout=GIT_TIMEOUT_S,
                              env=clean_env(passed | {"GIT_DIR": str(self.git_dir)} | (env or {})))
        if check and proc.returncode != 0:
            raise GitReadError(f"git {' '.join(args[:2])} failed: {proc.stderr.decode(errors='replace')[:300]}")
        return proc

    def rev(self, name: str) -> str:
        proc = self.git(["rev-parse", "--verify", "--quiet", f"{name}^{{commit}}"], check=False)
        return proc.stdout.decode().strip() if proc.returncode == 0 else ""

    def is_ancestor(self, old: str, new: str) -> bool:
        return self.git(["merge-base", "--is-ancestor", old, new], check=False).returncode == 0

    def commits(self, seed: str, tip: str) -> list[tuple[str, list[str], int]]:
        """(commit, parents, committer time) for every commit after `seed` up to `tip`, oldest first."""
        out = self.git(["rev-list", "--reverse", "--topo-order", "--parents", "--timestamp", f"{seed}..{tip}"]).stdout.decode()
        found = []
        for line in out.splitlines():
            stamp, commit, *parents = line.split()
            found.append((commit, parents, int(stamp)))
        return found

    def commit_time(self, commit: str) -> int:
        return int(self.git(["show", "-s", "--format=%ct", commit]).stdout.decode().strip())

    def parents(self, commit: str) -> list[str]:
        return self.git(["rev-list", "--parents", "-n", "1", commit]).stdout.decode().split()[1:]

    def signed_by(self, commit: str, allowed_signers: Path, also: tuple[str, ...] = ()) -> bool:
        """Whether `commit` is signed by a key in `allowed_signers`, or by one of the public keys in `also` (the state
        writers an operator list names, 0079 point 4)."""
        if not also:
            return self._verify(commit, allowed_signers)
        with tempfile.TemporaryDirectory(prefix="state-signers-") as tmp:
            signers = Path(tmp) / "allowed_signers"
            signers.write_text(allowed_signers.read_text() + "".join(f"{WRITER_PRINCIPAL} {key}\n" for key in also))
            return self._verify(commit, signers)

    def _verify(self, commit: str, allowed_signers: Path) -> bool:
        flags = ["-c", "gpg.format=ssh", "-c", f"gpg.ssh.allowedSignersFile={allowed_signers}"]
        return self.git(["verify-commit", commit], check=False, flags=flags).returncode == 0

    def tree(self, commit: str) -> dict[str, str]:
        """path -> blob id of every regular file in the commit's tree. Anything that is not a plain file is refused."""
        if commit not in self._trees:
            found = {}
            for item in self.git(["ls-tree", "-r", "-z", "--full-tree", commit]).stdout.split(b"\0"):
                if not item:
                    continue
                meta, raw = item.split(b"\t", 1)
                mode, kind, sha = meta.decode().split()
                if kind != "blob" or mode != MODE_FILE:
                    raise GitReadError(f"{raw!r}: mode {mode} {kind}; the state holds plain files only")
                found[_text(raw)] = sha
            self._trees[commit] = found
        return self._trees[commit]

    def changes(self, parent: str, commit: str) -> list[tuple[str, str]]:
        """(status, path) of every path that differs, renames and copies switched off."""
        raw = self.git(["diff-tree", "-r", "-z", "--name-status", "--no-renames", "--no-ext-diff", parent, commit]).stdout
        parts = [_text(p) for p in raw.split(b"\0") if p]
        return list(zip(parts[0::2], parts[1::2]))

    def load(self, shas: list[str]) -> None:
        wanted = [s for s in dict.fromkeys(shas) if s not in self._blobs]
        if not wanted:
            return
        out = self.git(["cat-file", "--batch"], input="".join(s + "\n" for s in wanted).encode()).stdout
        offset = 0
        for sha in wanted:
            header, _, _rest = out[offset:].partition(b"\n")
            fields = header.split()
            if len(fields) != 3 or fields[1] != b"blob":
                raise GitReadError(f"{sha}: not a blob in the repository")
            size = int(fields[2])
            start = offset + len(header) + 1
            self._blobs[sha] = out[start:start + size]
            offset = start + size + 1

    def blob(self, sha: str) -> bytes:
        self.load([sha])
        return self._blobs[sha]

    def sha256(self, sha: str) -> str:
        if sha not in self._sha256:
            self._sha256[sha] = hashlib.sha256(self.blob(sha)).hexdigest()
        return self._sha256[sha]


@dataclass
class View:
    """The files below one folder of one commit: what the differ and the request builder read."""

    repo: Repo
    entries: dict[str, str]  # path relative to the folder -> blob id

    @classmethod
    def of(cls, repo: Repo, commit: str, prefix: str = "") -> "View":
        tree = repo.tree(commit)
        return cls(repo, {p[len(prefix):]: s for p, s in tree.items() if p.startswith(prefix)})

    def read(self, path: str) -> bytes:
        return self.repo.blob(self.entries[path])

    def hashes(self) -> dict[str, str]:
        self.repo.load(list(self.entries.values()))
        return {path: self.repo.sha256(sha) for path, sha in self.entries.items()}

    def __contains__(self, path: str) -> bool:
        return path in self.entries


@dataclass
class Files:
    """The same interface over files held in memory: what Z1 has before a candidate is committed, and what tests build."""

    files: dict[str, bytes]

    def read(self, path: str) -> bytes:
        return self.files[path]

    def hashes(self) -> dict[str, str]:
        return {path: hashlib.sha256(data).hexdigest() for path, data in self.files.items()}

    def __contains__(self, path: str) -> bool:
        return path in self.files
