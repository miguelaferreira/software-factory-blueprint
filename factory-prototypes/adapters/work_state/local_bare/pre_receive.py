#!/usr/bin/env python3
"""pre-receive hook of the work-state repository (stdlib only; copied in with the modules it needs; 0110 point 5).

It accepts an update only if the only ref is the work branch, the update is a fast-forward (so the second of two
claims on one tip is refused by the host), and the history from the pinned root to the new tip folds: every commit
signed by a writer the confirmation state names, every path inside the layout and inside its writer's scope, records
only added, a claim only on a task nobody holds, an `expired` record only after the expiry by this host's clock.
"""

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from p18 import state as confirmation  # noqa: E402  (the copies beside this hook)
from p18.gitread import Repo, is_zero  # noqa: E402
from p20 import work  # noqa: E402

ENV = {"PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"), "HOME": "/nonexistent",
       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "LC_ALL": "C"}
REFUSED = "factory work refused"


def config(key: str) -> str:
    env = ENV | {"GIT_DIR": os.environ.get("GIT_DIR", ".")}
    return subprocess.run(["git", "config", "--get", key], capture_output=True, text=True, env=env, timeout=30).stdout.strip()


def host_clock() -> int:
    clock_file = config("factory.workClockFile")
    if clock_file and Path(clock_file).is_file():  # tests on an injected clock: the stand-in for this host's clock
        return int(float(Path(clock_file).read_text().strip()))
    return int(time.time())


def judge(old: str, new: str, ref: str, here: Path) -> str:
    if ref != work.REF:
        return f"ref-not-the-work-branch: {ref}"
    if is_zero(new) or is_zero(old):
        return "work-branch-deleted-or-not-seeded"
    repo = Repo(here, quarantine=True)
    if not repo.is_ancestor(old, new):
        return "not-fast-forward: another writer got there first"
    signers = Path(config("factory.stateSigners"))
    try:
        confirmed = confirmation.walk(Repo(Path(config("factory.stateRepository"))), config("factory.stateSeed"), signers,
                                      cache=here / "factory-state-verified.json")
        authority = work.Authority.of(confirmed, signers)
        cache, key = here / "factory-work-folded.json", authority.digest() + Path(work.__file__).read_text()
        known = None
        try:  # a folded prefix, remembered under these writers and this code: it saves time and decides nothing
            stored = json.loads(cache.read_text())
            known = work.WorkState(**stored["state"]) if stored["key"] == hashlib.sha256(key.encode()).hexdigest() else None
        except (OSError, ValueError, KeyError, TypeError):
            pass
        state = work.fold(repo, config("factory.workRoot"), authority, new, strict=True, now=host_clock(), new_after=old, known=known)
        cache.write_text(json.dumps({"key": hashlib.sha256(key.encode()).hexdigest(), "state": state.__dict__}))
    except (confirmation.StateInvalid, work.WorkInvalid) as exc:
        return str(exc)
    return ""


def main() -> int:
    here = Path(os.environ.get("GIT_DIR", ".")).resolve()
    lines = [line.split() for line in sys.stdin.read().splitlines() if line.strip()]
    problems = [judge(old, new, ref, here) for old, new, ref in lines]
    for problem in filter(None, problems):
        print(f"{REFUSED}: {problem}", file=sys.stderr)
    return 1 if any(problems) or not problems else 0


if __name__ == "__main__":
    sys.exit(main())
