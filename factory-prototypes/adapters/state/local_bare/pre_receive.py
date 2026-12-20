#!/usr/bin/env python3
"""pre-receive hook of the factory state repository (stdlib only; copied in with the verifier's modules).

It accepts an update only if all of this holds, and refuses the whole push otherwise:
  * the only ref is the state branch; it exists already (the operator seeded it), it is not deleted, and the update
    is a fast-forward;
  * the history from the pinned seed to the new tip verifies (`p18.state.walk`): every commit signed by the state
    writer with one parent, records only added, and every change of effect backed by a request that carries enough
    operator presence signatures, or by a rollback the rules allow;
  * the new commits carry a time close to this host's clock;
  * this file and the modules beside it are the active release's, as it stands before the push (0105 point 2).
Nothing in a pushed commit can configure the checks: git runs here with no user configuration.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from p18 import codes, state  # noqa: E402  (the copy beside this hook)
from p18.gitread import Repo, is_zero  # noqa: E402

ENV = {"PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"), "HOME": "/nonexistent",
       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "LC_ALL": "C"}
CACHE = "factory-state-verified.json"
HOOK_IN_RELEASE = "runner/adapters/state/local_bare/pre_receive.py"


def config(key: str) -> str:
    env = ENV | {"GIT_DIR": os.environ.get("GIT_DIR", ".")}
    return subprocess.run(["git", "config", "--get", key], capture_output=True, text=True, env=env, timeout=30).stdout.strip()


def judge(old: str, new: str, ref: str, repo: Repo, seed: str, signers: Path) -> str:
    """"" if the update may go in, else why not."""
    if ref != state.REF:
        return f"{codes.REF_NOT_THE_STATE_BRANCH}: {ref}: only {state.BRANCH} is updated here, and only by the state writer"
    if is_zero(new):
        return f"{codes.BRANCH_DELETED}: {state.BRANCH} cannot be deleted"
    if is_zero(old):
        return f"{codes.BRANCH_NOT_SEEDED}: {state.BRANCH} must be seeded by the operator before it is protected"
    if not repo.is_ancestor(old, new):
        return f"{codes.NOT_FAST_FORWARD}: {state.BRANCH} only grows from {old[:10]}"
    try:
        stale = state.hook_code_problem(repo, old, HOOK_IN_RELEASE, Path(__file__))
    except Exception as exc:  # noqa: BLE001 - a tip this hook cannot read is a tip it does not judge
        stale = f"the state at {old[:10]} cannot be read: {exc}"
    if stale:
        return f"{codes.HOOK_NOT_THE_RELEASES}: {stale}; the operator reinstalls the hooks (host/p18/reinstall-hooks.sh)"
    try:
        state.walk(repo, seed, signers, new, now=int(time.time()), new_after=old,
                   cache=Path(os.environ.get("GIT_DIR", ".")).resolve() / CACHE)
    except state.StateInvalid as exc:
        return str(exc)
    return ""


def main() -> int:
    seed, signers = config("factory.stateSeed"), config("factory.stateSigners")
    if not seed or not signers or not Path(signers).is_file():
        print(f"factory state refused: {codes.PROTECTION_NOT_CONFIGURED}: no seed or no state writer key", file=sys.stderr)
        return 1
    repo = Repo(Path(os.environ.get("GIT_DIR", ".")).resolve(), quarantine=True)
    lines = [line.split() for line in sys.stdin.read().splitlines() if line.strip()]
    problems = [judge(old, new, ref, repo, seed, Path(signers)) for old, new, ref in lines]
    for problem in filter(None, problems):
        print(f"factory state refused: {problem}", file=sys.stderr)
    return 1 if any(problems) or not problems else 0


if __name__ == "__main__":
    sys.exit(main())
