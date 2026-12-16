"""A local bare repository standing in for the git host (docs/decisions/0029).

`protect` installs the pre-receive hook, points it at the allowed signers file and turns on
git's own refusals of deletion and non-fast-forward updates (defence in depth, not the control).
"""

from __future__ import annotations

import shutil
from pathlib import Path

from p14.gitutil import Scratch, git

HOOK = Path(__file__).with_name("pre_receive.py")
REQUIREMENTS = (
    "a server-side hook (or a rule) that runs on every update of the protected branch and can refuse it",
    "the update's old and new commit, and every new commit's signature, available to that check",
    "SSH-signature verification of a commit against one registered public key (git verify-commit with "
    "gpg.ssh.allowedSignersFile, OpenSSH 8 and git 2.34 or later)",
    "push access to the protected branch limited to the merge identity (deploy key or bot account); the "
    "cells and the operator's own key hold no such access",
    "no force-push and no deletion of the protected branch",
    "refusal of every ref other than the protected branch, from any pusher",
)


class LocalBare:
    name = "local-bare"
    requirements = REQUIREMENTS

    def __init__(self, path: Path):
        self.path = Path(path)

    @property
    def url(self) -> str:
        return str(self.path)

    def init(self, branch: str) -> "LocalBare":
        git(["init", "--bare", f"--initial-branch={branch}", str(self.path)])
        return self

    def protect(self, branch: str, allowed_signers: Path) -> None:
        hook = self.path / "hooks" / "pre-receive"
        shutil.copyfile(HOOK, hook)
        hook.chmod(0o755)
        for key, value in (("factory.protectedBranch", branch), ("factory.allowedSigners", str(allowed_signers)),
                           ("receive.denyDeletes", "true"), ("receive.denyNonFastForwards", "true")):
            git(["config", key, value], env={"GIT_DIR": str(self.path)})

    def tip(self, branch: str) -> str:
        return git(["rev-parse", "--verify", f"refs/heads/{branch}"], env={"GIT_DIR": str(self.path)}).stdout.decode().strip()

    def push(self, scratch: Scratch, commit: str, branch: str) -> tuple[bool, str]:
        proc = scratch.git(["push", self.url, f"{commit}:refs/heads/{branch}"], check=False)
        return proc.returncode == 0, proc.stderr.decode(errors="replace").strip()
