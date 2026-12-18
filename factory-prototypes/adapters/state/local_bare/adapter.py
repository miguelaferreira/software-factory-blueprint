"""A local bare repository standing in for the host of the factory state repository (docs/decisions/0064).

`protect` installs the pre-receive hook with a copy of the verifier's modules beside it, and records the seed and the
state writer's key in the repository's configuration. On a real host those three are the administrator's; here they
are local files, which is the gap 0064 names.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from adapters.state.interface import StatePin
from p14.gitutil import Scratch, git
from p18 import CORE_MODULES
from p18.state import BRANCH, REF

HOOK = Path(__file__).with_name("pre_receive.py")
CORE_DIR = Path(__file__).resolve().parents[3] / "prototypes" / "p18-confirmation-flow" / "src" / "p18"
HOOK_PACKAGE = "p18"
SEED_AUTHOR = {"GIT_AUTHOR_NAME": "Operator", "GIT_AUTHOR_EMAIL": "op@factory.invalid",
               "GIT_COMMITTER_NAME": "Operator", "GIT_COMMITTER_EMAIL": "op@factory.invalid"}
REQUIREMENTS = (
    "a server-side check on every update of the state branch that can refuse it and can run a program: the verifier "
    "needs the old and new trees and ssh-keygen 8.2 or later (a required status check after the push is not this)",
    "push access to the state branch for the state-writer identity only; no cell, not the merge identity, not an operator's own key",
    "no force-push, no deletion, and no other ref",
    "SSH-signature verification of a commit against one registered key",
    "the hook's configuration (the seed, the state writer's key, the verifier's code) changeable only by the host's "
    "administrator, with a credential Z1 does not hold",
    "read access to the state for the product remote's check",
    "a clock the state writer does not set",
)


def install_verifier(hooks: Path) -> None:
    """Copy the verifier's modules next to a hook, so the hook depends on nothing in the factory checkout."""
    target = hooks / HOOK_PACKAGE
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)
    for module in ("__init__", *CORE_MODULES):
        shutil.copyfile(CORE_DIR / f"{module}.py", target / f"{module}.py")


class LocalBareState:
    name = "local-bare"
    requirements = REQUIREMENTS

    def __init__(self, path: Path):
        self.path = Path(path)

    @property
    def url(self) -> str:
        return str(self.path)

    def init(self) -> "LocalBareState":
        git(["init", "--bare", f"--initial-branch={BRANCH}", str(self.path)])
        return self

    def seed(self, files: dict[str, bytes], message: str) -> str:
        with tempfile.TemporaryDirectory(prefix="state-seed-") as tmp:
            checkout = Path(tmp)
            for name, data in files.items():
                path = checkout / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            env = {"GIT_DIR": str(checkout / ".git"), "GIT_WORK_TREE": str(checkout), **SEED_AUTHOR}
            git(["init", "-q", f"--initial-branch={BRANCH}", str(checkout)])
            git(["add", "-A"], env=env)
            git(["commit", "-q", "-m", message], env=env)
            git(["push", "-q", self.url, f"{BRANCH}:{BRANCH}"], env=env)
        return self.tip()

    def protect(self, seed: str, signers: Path) -> StatePin:
        hooks = self.path / "hooks"
        hooks.mkdir(exist_ok=True)
        install_verifier(hooks)
        hook = hooks / "pre-receive"
        shutil.copyfile(HOOK, hook)
        hook.chmod(0o755)
        for key, value in (("factory.stateSeed", seed), ("factory.stateSigners", str(signers)),
                           ("receive.denyDeletes", "true"), ("receive.denyNonFastForwards", "true")):
            git(["config", key, value], env={"GIT_DIR": str(self.path)})
        return self.pin()

    def pin(self) -> StatePin:
        def read(key: str) -> str:
            return subprocess.run(["git", "config", "--get", key], capture_output=True, text=True,
                                  env={"GIT_DIR": str(self.path), "PATH": "/usr/bin:/bin:/opt/homebrew/bin"}).stdout.strip()
        return StatePin(self.url, read("factory.stateSeed"), read("factory.stateSigners"))

    def tip(self) -> str:
        return git(["rev-parse", "--verify", REF], env={"GIT_DIR": str(self.path)}).stdout.decode().strip()

    def push(self, scratch: Scratch, commit: str) -> tuple[bool, str]:
        proc = scratch.git(["push", self.url, f"{commit}:{REF}"], check=False)
        return proc.returncode == 0, proc.stderr.decode(errors="replace").strip()
