"""Patches between two sets of files, made in a scratch repository that nothing else reads."""

from __future__ import annotations

import tempfile
from pathlib import Path

from p14.gitutil import git
from p2.repos import write_files

WHO = ["-c", "user.name=factory", "-c", "user.email=factory@factory.invalid"]


def between(old: dict[str, bytes], new: dict[str, bytes]) -> bytes:
    """The patch that turns `old` into `new`. A name missing from `new` is deleted."""
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder) / "repo"
        write_files(work, old)
        git(["init", "-q"], cwd=work)
        git(["add", "-A", "-f"], cwd=work)
        git([*WHO, "commit", "-q", "-m", "base"], cwd=work)
        for name in old.keys() - new.keys():
            (work / name).unlink()
        write_files(work, {n: d for n, d in new.items() if old.get(n) != d})
        git(["add", "-A", "-f"], cwd=work)
        return git(["diff", "--cached", "--binary", "--full-index", "HEAD"], cwd=work).stdout
