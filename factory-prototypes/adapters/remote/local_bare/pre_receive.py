#!/usr/bin/env python3
"""pre-receive hook of the protected remote (stdlib only; copied into the bare repository).

It accepts an update only if all of this holds, and refuses the whole push otherwise:
  * the ref is the protected branch (`factory.protectedBranch`); no other ref is ever updated;
  * the branch is not deleted and the update is a fast-forward;
  * every new commit carries a valid SSH signature by a key in `factory.allowedSigners`, which holds
    the merge identity's key and nothing else (so the operator's manifest key does not pass);
  * the new tip is a merge: two parents, the first being the branch's old tip;
  * the merge's `Factory-Gate-Set` trailer is the gate-set version of the release that is active in the factory state
    this remote is configured with. The hook walks that state from its pinned seed and verifies the operators'
    signatures itself, with the copy of the verifier beside it (0094 point 4).
Nothing in a pushed commit can configure the checks: git runs here with no user configuration.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from p18 import codes, state as factory_state  # noqa: E402  (the copy beside this hook)
from p18.gitread import Repo, is_zero  # noqa: E402

GATE_SET_TRAILER = re.compile(r"^Factory-Gate-Set: ([0-9a-f]{64})$", re.M)
STATE_CACHE = "factory-state-verified.json"
HOOK_IN_RELEASE = "runner/adapters/remote/local_bare/pre_receive.py"

ENV = {"PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"), "HOME": "/nonexistent",
       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "LC_ALL": "C"}
KEEP = ("GIT_DIR", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_QUARANTINE_PATH")


def git(*args: str, allowed: str = "") -> subprocess.CompletedProcess:
    env = ENV | {k: os.environ[k] for k in KEEP if k in os.environ}
    flags = ["-c", "gpg.format=ssh", "-c", f"gpg.ssh.allowedSignersFile={allowed}"] if allowed else []
    return subprocess.run(["git", *flags, *args], capture_output=True, text=True, env=env, timeout=60)


def confirmed(new: str, state: tuple[str, str, str]) -> str:
    """"" if the merge was made under the gate set of the active confirmed release, else why not."""
    named = GATE_SET_TRAILER.findall(git("show", "-s", "--format=%B", new).stdout)
    if len(named) != 1:
        return f"{codes.GATE_SET_NOT_CONFIRMED}: the merge {new[:10]} does not name one gate-set version"
    repository, seed, signers = state
    if not (repository and seed and signers and Path(signers).is_file()):
        return f"{codes.STATE_NOT_CONFIGURED}: the remote names no factory state to check the gate set against"
    cache = Path(os.environ.get("GIT_DIR", ".")).resolve() / STATE_CACHE
    try:
        found = factory_state.walk(Repo(Path(repository)), seed, Path(signers), cache=cache)
    except factory_state.StateInvalid as exc:
        return f"{codes.GATE_SET_NOT_CONFIRMED}: the factory state does not verify: {exc}"
    stale = factory_state.hook_code_problem(found.repo, found.tip, HOOK_IN_RELEASE, Path(__file__))
    if stale:
        return f"{codes.HOOK_NOT_THE_RELEASES}: {stale}; the operator reinstalls the hooks (host/p18/reinstall-hooks.sh)"
    if not found.control.release or found.gate_set != named[0]:
        return (f"{codes.GATE_SET_NOT_CONFIRMED}: the merge was made under gate set {named[0][:16]}, which is not the gate set of the active confirmed "
                f"release ({found.gate_set[:16] or 'none'})")
    return ""


def judge(old: str, new: str, ref: str, branch: str, allowed: str, state: tuple[str, str, str]) -> str:
    """"" if the update may go in, else why not."""
    if ref != f"refs/heads/{branch}":
        return f"{ref}: only {branch} is updated here, and only by the factory's merge"
    if is_zero(new):
        return f"{branch} cannot be deleted"
    if is_zero(old):
        return f"{branch} must exist before it is protected; the first commit is seeded by the operator"
    if git("merge-base", "--is-ancestor", old, new).returncode != 0:
        return f"{branch}: not a fast-forward of {old[:10]}"
    listed = git("rev-list", f"{old}..{new}").stdout.split()
    if not listed:
        return f"{branch}: no new commit"
    for commit in listed:
        if git("verify-commit", commit, allowed=allowed).returncode != 0:
            return f"commit {commit[:10]} is not signed by the factory's merge identity"
    parents = git("rev-list", "--parents", "-n", "1", new).stdout.split()[1:]
    if len(parents) != 2 or parents[0] != old:
        return f"the new tip {new[:10]} is not a merge onto {old[:10]}"
    return confirmed(new, state)


def main() -> int:
    branch = git("config", "--get", "factory.protectedBranch").stdout.strip()
    allowed = git("config", "--get", "factory.allowedSigners").stdout.strip()
    if not branch or not allowed:
        print("refused: the remote's protection is not configured", file=sys.stderr)
        return 1
    state = tuple(git("config", "--get", key).stdout.strip() for key in ("factory.stateRepository", "factory.stateSeed", "factory.stateSigners"))
    problems = [judge(*line.split(), branch, allowed, state) for line in sys.stdin.read().splitlines() if line.strip()]
    for problem in filter(None, problems):
        print(f"factory remote refused: {problem}", file=sys.stderr)
    return 1 if any(problems) or not problems else 0


if __name__ == "__main__":
    sys.exit(main())
