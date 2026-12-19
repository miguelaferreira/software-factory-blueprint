"""A local bare repository standing in for the git host (docs/decisions/0029).

`protect` installs the pre-receive hook with a copy of the confirmation verifier beside it, points it at the
allowed signers file and at the factory state it must read (0069), and turns on git's own refusals of deletion and
non-fast-forward updates (defence in depth, not the control).
"""

from __future__ import annotations

from pathlib import Path

from adapters.state.interface import StatePin
from adapters.state.local_bare.adapter import install_hook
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
    "read access to the factory state repository and the means to run its verifier (ssh-keygen 8.2 or later), so the "
    "check can refuse a merge whose gate-set version is not the active confirmed release's (0069)",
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

    def protect(self, branch: str, allowed_signers: Path, state: StatePin) -> None:
        install_hook(self.path / "hooks", HOOK.read_bytes())
        for key, value in (("factory.protectedBranch", branch), ("factory.allowedSigners", str(allowed_signers)),
                           ("factory.stateRepository", state.repository), ("factory.stateSeed", state.seed),
                           ("factory.stateSigners", state.signers),
                           ("receive.denyDeletes", "true"), ("receive.denyNonFastForwards", "true")):
            git(["config", key, value], env={"GIT_DIR": str(self.path)})

    def reinstall(self, hook: bytes, modules: dict[str, bytes]) -> None:
        """Replace the hook and the verifier modules beside it with a release's (0080 point 2). An operator step."""
        install_hook(self.path / "hooks", hook, modules)

    def state_pin(self) -> StatePin:
        def read(key: str) -> str:
            return git(["config", "--get", key], env={"GIT_DIR": str(self.path)}, check=False).stdout.decode().strip()
        return StatePin(read("factory.stateRepository"), read("factory.stateSeed"), read("factory.stateSigners"))

    def tip(self, branch: str) -> str:
        return git(["rev-parse", "--verify", f"refs/heads/{branch}"], env={"GIT_DIR": str(self.path)}).stdout.decode().strip()

    def push(self, scratch: Scratch, commit: str, branch: str) -> tuple[bool, str]:
        proc = scratch.git(["push", self.url, f"{commit}:refs/heads/{branch}"], check=False)
        return proc.returncode == 0, proc.stderr.decode(errors="replace").strip()
