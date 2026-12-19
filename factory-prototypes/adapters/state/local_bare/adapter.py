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
HOOK_IN_RELEASE = "runner/adapters/state/local_bare/pre_receive.py"
OBJECT_FORMAT = "sha256"  # 0080 point 4: the factory repository's own format; git's default would be SHA-1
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


def install_verifier(hooks: Path, modules: dict[str, bytes] | None = None) -> None:
    """Put the verifier's modules next to a hook, so the hook depends on nothing in the factory checkout. From the
    checkout by default (a seed is made by hand from it); from a release's bytes when `modules` is given."""
    target = hooks / HOOK_PACKAGE
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)
    if modules is None:
        modules = {f"{module}.py": (CORE_DIR / f"{module}.py").read_bytes() for module in ("__init__", *CORE_MODULES)}
    for name, data in modules.items():
        (target / name).write_bytes(data)


def install_hook(hooks: Path, hook: bytes, modules: dict[str, bytes] | None = None) -> None:
    hooks.mkdir(exist_ok=True)
    install_verifier(hooks, modules)
    path = hooks / "pre-receive"
    path.write_bytes(hook)
    path.chmod(0o755)


class LocalBareState:
    name = "local-bare"
    requirements = REQUIREMENTS

    def __init__(self, path: Path):
        self.path = Path(path)

    @property
    def url(self) -> str:
        return str(self.path)

    def init(self) -> "LocalBareState":
        git(["init", "--bare", f"--object-format={OBJECT_FORMAT}", f"--initial-branch={BRANCH}", str(self.path)])
        return self

    def seed(self, files: dict[str, bytes], message: str) -> str:
        with tempfile.TemporaryDirectory(prefix="state-seed-") as tmp:
            checkout = Path(tmp)
            for name, data in files.items():
                path = checkout / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            env = {"GIT_DIR": str(checkout / ".git"), "GIT_WORK_TREE": str(checkout), **SEED_AUTHOR}
            git(["init", "-q", f"--object-format={OBJECT_FORMAT}", f"--initial-branch={BRANCH}", str(checkout)])
            git(["add", "-A"], env=env)
            git(["commit", "-q", "-m", message], env=env)
            git(["push", "-q", self.url, f"{BRANCH}:{BRANCH}"], env=env)
        return self.tip()

    def protect(self, seed: str, signers: Path) -> StatePin:
        install_hook(self.path / "hooks", HOOK.read_bytes())
        for key, value in (("factory.stateSeed", seed), ("factory.stateSigners", str(signers)),
                           ("receive.denyDeletes", "true"), ("receive.denyNonFastForwards", "true")):
            git(["config", key, value], env={"GIT_DIR": str(self.path)})
        return self.pin()

    def reinstall(self, hook: bytes, modules: dict[str, bytes]) -> None:
        """Replace the hook and the modules it carries with a release's (0080 point 2). An operator step: on a real
        host it takes the administrator's credential, which Z1 does not hold."""
        install_hook(self.path / "hooks", hook, modules)

    def fetch(self) -> None:
        """Nothing to bring: a reader of this repository reads the host's copy itself."""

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


class ClonedState:
    """A second checkout's copy of the state (0079 point 3): a bare clone that reads its own objects, pushes to the
    host's repository, and brings the host's history in with `fetch`. The host's hook judges every push; this clone's
    reader verifies what it fetched from the same pinned seed."""

    name = "local-bare-clone"
    requirements = REQUIREMENTS

    def __init__(self, path: Path, origin: str):
        self.path, self.origin = Path(path), origin

    @classmethod
    def clone(cls, origin: str, path: Path) -> "ClonedState":
        git(["clone", "-q", "--bare", origin, str(path)])
        return cls(path, origin)

    @property
    def url(self) -> str:
        return str(self.path)

    def seed(self, files: dict[str, bytes], message: str) -> str:
        raise RuntimeError("a clone is not seeded: the operator seeds the host's repository once")

    def protect(self, seed: str, signers: Path) -> StatePin:
        """What this checkout's readers pin: its own copy, the seed, and the state writer the seed was pinned with."""
        return StatePin(self.url, seed, str(signers))

    def pin(self) -> StatePin:
        raise RuntimeError("a clone holds no pin of its own: the checkout that made it keeps the seed and the writer's key")

    def fetch(self) -> None:
        git(["fetch", "-q", self.origin, f"{REF}:{REF}"], env={"GIT_DIR": str(self.path)})

    def tip(self) -> str:
        return git(["rev-parse", "--verify", REF], env={"GIT_DIR": str(self.path)}).stdout.decode().strip()

    def push(self, scratch: Scratch, commit: str) -> tuple[bool, str]:
        proc = scratch.git(["push", self.origin, f"{commit}:{REF}"], check=False)
        if proc.returncode == 0:
            self.fetch()
        return proc.returncode == 0, proc.stderr.decode(errors="replace").strip()
