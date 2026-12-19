"""The state writer: Z1's one identity for the factory state repository, and the one place a state commit is made
(0064 point 2). Its key is a file on the operator's disk, like the merge identity's (0029), so its signature is
consistency: what gives a state change effect is the operator signatures inside it, which every reader checks."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from p14.gitutil import Scratch, clean_env, scratch

STATE_KEY = "state_writer_ed25519"
STATE_PRINCIPAL = "state@factory"
AUTHOR = ("Factory State", "state@factory.invalid")


class StateRefused(RuntimeError):
    """The state repository's host refused a push. The message is the host's."""


class StateWriter:
    def __init__(self, key_dir: Path):
        self.private = Path(key_dir) / STATE_KEY
        self.public = Path(key_dir) / f"{STATE_KEY}.pub"
        self.allowed_signers = Path(key_dir) / "state_allowed_signers"

    def ensure(self) -> "StateWriter":
        if not self.private.exists():
            self.private.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", STATE_PRINCIPAL, "-f", str(self.private)],
                           check=True, capture_output=True, stdin=subprocess.DEVNULL, env=clean_env(), timeout=30)
        self.allowed_signers.write_text(f"{STATE_PRINCIPAL} {self.public.read_text().strip()}\n")
        return self


def build_commit(sc: Scratch, parent: str, files: dict[str, bytes], message: str, key: Path | None, *,
                 remove: tuple[str, ...] = (), when: int | None = None, parents: list[str] | None = None) -> str:
    """A commit on `parent` with `files` written and `remove` deleted, signed with `key` (unsigned if None)."""
    if parent:
        sc.git(["read-tree", parent])
    with tempfile.TemporaryDirectory(prefix="state-blobs-") as tmp:
        names = sorted(files)
        for index, name in enumerate(names):
            (Path(tmp) / str(index)).write_bytes(files[name])
        listing = "".join(f"{Path(tmp) / str(i)}\n" for i in range(len(names))).encode()
        shas = sc.git(["hash-object", "-w", "--stdin-paths"], input=listing).stdout.decode().split() if names else []
    if names:
        sc.git(["update-index", "--add", "--index-info"], input="".join(f"100644 {sha}\t{name}\n" for sha, name in zip(shas, names)).encode())
    if remove:  # mode 0 removes an entry; `--force-remove` wants a work tree, and there is none
        sc.git(["update-index", "--index-info"], input="".join(f"0 {sc.zero()}\t{name}\n" for name in remove).encode())
    tree = sc.git(["write-tree"]).stdout.decode().strip()
    name, email = AUTHOR
    env = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}
    if when is not None:
        env |= {"GIT_AUTHOR_DATE": f"{when} +0000", "GIT_COMMITTER_DATE": f"{when} +0000"}
    flags = ["-c", "gpg.format=ssh", "-c", f"user.signingkey={key}"] if key else []
    args = [*flags, "commit-tree", *(["-S"] if key else []), tree]
    for p in (parents if parents is not None else [parent] if parent else []):
        args += ["-p", p]
    return sc.git(args, input=message.encode(), env=env).stdout.decode().strip()


def write(repository, writer: StateWriter, parent: str, files: dict[str, bytes], message: str, *, when: int | None = None) -> str:
    """Commit `files` on `parent` as the state writer and push; StateRefused with the host's words if it says no."""
    with scratch(Path(repository.url)) as sc:
        commit = build_commit(sc, parent, files, message, writer.private, when=when)
        accepted, said = repository.push(sc, commit)
    if not accepted:  # the host's own lines first: a long refusal must not push its code out of what is kept
        hooks_words = "\n".join(line for line in said.splitlines() if "refused:" in line)
        raise StateRefused((hooks_words or said)[-1200:])
    return commit
