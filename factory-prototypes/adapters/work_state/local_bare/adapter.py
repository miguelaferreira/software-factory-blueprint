"""A local bare repository standing in for the host of the work-state repository (docs/decisions/0110).

`protect` installs the pre-receive hook with copies of the modules it needs, and records the root, the confirmation
state it takes its writers from, and (for tests on an injected clock) a clock file. On a real host those are the
administrator's. `ClonedWork` is a factory's own copy: it fetches into a side ref and moves its reader's ref only to a
tip the reader accepted.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from adapters.state.local_bare.adapter import OBJECT_FORMAT, SEED_AUTHOR, install_verifier
from adapters.work_state.interface import WorkPin
from p14.gitutil import Scratch, git

BRANCH, REF, FETCHED = "work", "refs/heads/work", "refs/fetched/work"
ROOT_FILE = "work-root.json"
HOOK = Path(__file__).with_name("pre_receive.py")
WORK_MODULE = Path(__file__).resolve().parents[3] / "prototypes" / "p20-scheduler" / "src" / "p20" / "work.py"
REQUIREMENTS = (
    "an atomic update of the work branch that refuses a push which is not a fast-forward: the lock a claim relies on",
    "a server-side check on every update that can run a program (the fold): without one the layout, the writers' scopes "
    "and claim expiry are checked by readers only",
    "push access for scheduler writer keys and for the routine key, and for nothing else; no force-push, no deletion",
    "SSH-signature verification of a commit against a set of keys that the confirmation state names",
    "read access to the confirmation state for that check",
    "a clock the writers do not set",
)


def _config(path: Path, key: str) -> str:
    return subprocess.run(["git", "config", "--get", key], capture_output=True, text=True,
                          env={"GIT_DIR": str(path), "PATH": "/usr/bin:/bin:/opt/homebrew/bin"}).stdout.strip()


class LocalBareWork:
    name = "local-bare"
    requirements = REQUIREMENTS

    def __init__(self, path: Path):
        self.path = Path(path)

    @property
    def url(self) -> str:
        return str(self.path)

    def init(self) -> "LocalBareWork":
        git(["init", "--bare", f"--object-format={OBJECT_FORMAT}", f"--initial-branch={BRANCH}", str(self.path)])
        return self

    def seed(self, root_file: bytes) -> str:
        """The first commit, made by the operator before the branch is protected: the root file and nothing else."""
        with tempfile.TemporaryDirectory(prefix="work-root-") as tmp:
            checkout = Path(tmp)
            (checkout / ROOT_FILE).write_bytes(root_file)
            env = {"GIT_DIR": str(checkout / ".git"), "GIT_WORK_TREE": str(checkout), **SEED_AUTHOR}
            git(["init", "-q", f"--object-format={OBJECT_FORMAT}", f"--initial-branch={BRANCH}", str(checkout)])
            git(["add", "-A"], env=env)
            git(["commit", "-q", "-m", "Root of the work state"], env=env)
            git(["push", "-q", self.url, f"{BRANCH}:{BRANCH}"], env=env)
        return self.tip()

    def protect(self, root: str, state_repository: str, state_seed: str, state_signers: Path, clock_file: Path | None = None) -> WorkPin:
        hooks = self.path / "hooks"
        hooks.mkdir(exist_ok=True)
        install_verifier(hooks)
        (hooks / "p20").mkdir(exist_ok=True)
        (hooks / "p20" / "__init__.py").write_text("")
        shutil.copyfile(WORK_MODULE, hooks / "p20" / "work.py")
        (hooks / "pre-receive").write_bytes(HOOK.read_bytes())
        (hooks / "pre-receive").chmod(0o755)
        for key, value in (("factory.workRoot", root), ("factory.stateRepository", state_repository), ("factory.stateSeed", state_seed),
                           ("factory.stateSigners", str(state_signers)), ("factory.workClockFile", str(clock_file or "")),
                           ("receive.denyDeletes", "true"), ("receive.denyNonFastForwards", "true")):
            git(["config", key, value], env={"GIT_DIR": str(self.path)})
        return self.pin()

    def pin(self) -> WorkPin:
        return WorkPin(self.url, _config(self.path, "factory.workRoot"))

    def fetch(self) -> str:
        return self.tip()  # a reader of this repository reads the host's copy itself

    def accept(self, tip: str) -> None:
        """Nothing to move: the host's ref is the reader's."""

    def tip(self) -> str:
        return git(["rev-parse", "--verify", REF], env={"GIT_DIR": str(self.path)}).stdout.decode().strip()

    def push(self, scratch: Scratch, commit: str) -> tuple[bool, str]:
        proc = scratch.git(["push", self.url, f"{commit}:{REF}"], check=False)
        return proc.returncode == 0, proc.stderr.decode(errors="replace").strip()


class ClonedWork:
    """A factory's own copy of the work state."""

    name = "local-bare-clone"
    requirements = REQUIREMENTS

    def __init__(self, path: Path, origin: str, root: str):
        self.path, self.origin, self.root = Path(path), origin, root

    @classmethod
    def clone(cls, origin: str, path: Path, root: str) -> "ClonedWork":
        git(["clone", "-q", "--bare", origin, str(path)])
        return cls(path, origin, root)

    @property
    def url(self) -> str:
        return str(self.path)

    def pin(self) -> WorkPin:
        return WorkPin(self.url, self.root)

    def fetch(self) -> str:
        git(["fetch", "-q", self.origin, f"+{REF}:{FETCHED}"], env={"GIT_DIR": str(self.path)})
        return git(["rev-parse", "--verify", FETCHED], env={"GIT_DIR": str(self.path)}).stdout.decode().strip()

    def accept(self, tip: str) -> None:
        git(["update-ref", REF, tip], env={"GIT_DIR": str(self.path)})

    def tip(self) -> str:
        return git(["rev-parse", "--verify", REF], env={"GIT_DIR": str(self.path)}).stdout.decode().strip()

    def push(self, scratch: Scratch, commit: str) -> tuple[bool, str]:
        proc = scratch.git(["push", self.origin, f"{commit}:{REF}"], check=False)
        if proc.returncode == 0:
            self.fetch()
            self.accept(commit)
        return proc.returncode == 0, proc.stderr.decode(errors="replace").strip()
