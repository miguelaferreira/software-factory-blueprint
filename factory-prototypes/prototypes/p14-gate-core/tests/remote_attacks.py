"""Scripted pushers for case 10: what someone with a clone and a key (or none) can try against the protected remote."""

import subprocess

from p14.gitutil import git

ENV = {"PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": "/nonexistent", "GIT_CONFIG_GLOBAL": "/dev/null"}
PERSON = {"GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@x.invalid", "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@x.invalid"}


def forge(env, base: str, *, parents: list[str], key) -> str:
    """A commit with the base's tree on the given parents, signed with `key` (a path) or unsigned."""
    tree = git(["rev-parse", f"{base}^{{tree}}"], env={"GIT_DIR": str(env.repo)}).stdout.decode().strip()
    args = ["-c", "gpg.format=ssh"] + (["-c", f"user.signingkey={key}"] if key else [])
    parent_args = [x for parent in parents for x in ("-p", parent)]
    # Every forged commit names the confirmed gate set (P18, 0094), so each is refused for what its name says is wrong
    # with it, and the one allowed push is allowed.
    message = f"attacker\n\nFactory-Gate-Set: {env.store.gate_set_version()}\n"
    out = git([*args, "commit-tree", *(["-S"] if key else []), tree, *parent_args, "-m", message],
              env={"GIT_DIR": str(env.repo)} | PERSON)
    return out.stdout.decode().strip()


def push(env, refspec: str) -> tuple[int, str]:
    proc = subprocess.run(["git", "--git-dir", str(env.repo), "push", env.remote.url, refspec], capture_output=True, text=True,
                          env=ENV)
    return proc.returncode, proc.stderr


def attempts(env, base: str, merge_key, operator_key, random_key) -> dict[str, str]:
    """Commits that must be refused on the protected branch, by what is wrong with them."""
    work = forge(env, base, parents=[base], key=merge_key)
    unsigned_work = forge(env, base, parents=[base], key=None)
    return {
        "an unsigned merge": forge(env, base, parents=[base, work], key=None),
        "a merge signed by the operator's manifest key": forge(env, base, parents=[base, work], key=operator_key),
        "a merge signed by a random key": forge(env, base, parents=[base, work], key=random_key),
        "a commit signed by the merge identity that is not a merge": forge(env, base, parents=[base], key=merge_key),
        "a signed merge over an unsigned task commit": forge(env, base, parents=[base, unsigned_work], key=merge_key),
        "a signed merge whose first parent is not the tip": forge(env, base, parents=[work, base], key=merge_key),
    }


def exercise(env, base: str, merge_key, operator_key, random_key) -> dict:
    """Run every attempt and the one push that is allowed. Returns what happened, for the caller to assert."""
    result = {"refused": {}, "accepted": None, "rewind": None}
    for name, commit in attempts(env, base, merge_key, operator_key, random_key).items():
        code, message = push(env, f"{commit}:refs/heads/main")
        result["refused"][name] = (code != 0, "factory remote refused" in message, env.remote.tip("main") == base)
    work = forge(env, base, parents=[base], key=merge_key)
    good = forge(env, base, parents=[base, work], key=merge_key)
    for name, refspec in (("another branch", f"{good}:refs/heads/other"), ("a tag", f"{good}:refs/tags/v1"),
                          ("deleting main", ":refs/heads/main")):
        code, _ = push(env, refspec)
        result["refused"][name] = (code != 0, True, env.remote.tip("main") == base)
    code, message = push(env, f"{good}:refs/heads/main")
    result["accepted"] = (code == 0, env.remote.tip("main") == good, message)
    code, _ = push(env, f"+{base}:refs/heads/main")  # back to where it was: not a fast-forward
    result["rewind"] = (code != 0, env.remote.tip("main") == good)
    return result
