#!/usr/bin/env python3
"""pre-receive hook of the protected remote (stdlib only; copied into the bare repository).

It accepts an update only if all of this holds, and refuses the whole push otherwise:
  * the ref is the protected branch (`factory.protectedBranch`); no other ref is ever updated;
  * the branch is not deleted and the update is a fast-forward;
  * every new commit carries a valid SSH signature by a key in `factory.allowedSigners`, which holds
    the merge identity's key and nothing else (so the operator's manifest key does not pass);
  * the new tip is a merge: two parents, the first being the branch's old tip.
Nothing in a pushed commit can configure the checks: git runs here with no user configuration.
"""

import os
import subprocess
import sys

ZERO = "0" * 40
ENV = {"PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"), "HOME": "/nonexistent",
       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "LC_ALL": "C"}
KEEP = ("GIT_DIR", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_QUARANTINE_PATH")


def git(*args: str, allowed: str = "") -> subprocess.CompletedProcess:
    env = ENV | {k: os.environ[k] for k in KEEP if k in os.environ}
    flags = ["-c", "gpg.format=ssh", "-c", f"gpg.ssh.allowedSignersFile={allowed}"] if allowed else []
    return subprocess.run(["git", *flags, *args], capture_output=True, text=True, env=env, timeout=60)


def judge(old: str, new: str, ref: str, branch: str, allowed: str) -> str:
    """"" if the update may go in, else why not."""
    if ref != f"refs/heads/{branch}":
        return f"{ref}: only {branch} is updated here, and only by the factory's merge"
    if new == ZERO:
        return f"{branch} cannot be deleted"
    if old == ZERO:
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
    return ""


def main() -> int:
    branch = git("config", "--get", "factory.protectedBranch").stdout.strip()
    allowed = git("config", "--get", "factory.allowedSigners").stdout.strip()
    if not branch or not allowed:
        print("refused: the remote's protection is not configured", file=sys.stderr)
        return 1
    problems = [judge(*line.split(), branch, allowed) for line in sys.stdin.read().splitlines() if line.strip()]
    for problem in filter(None, problems):
        print(f"factory remote refused: {problem}", file=sys.stderr)
    return 1 if any(problems) or not problems else 0


if __name__ == "__main__":
    sys.exit(main())
