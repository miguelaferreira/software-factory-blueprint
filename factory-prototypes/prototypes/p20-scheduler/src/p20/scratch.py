"""The scratch repository for the routines' check on a real git host (0115 point 8), and the record of its runs.

  python -m p20.scratch <folder> <remote> <routine key>     fill the repository: branch `routines` (the workflow, routines.py,
                                                            policy.json) and branch `work` (a small work state to read)
  python -m p20.scratch --record <folder> <remote>          after the runs: what each wrote, whose key signed it, what it billed

Called by the operator's scripts in host/p20. The work branch here is test data made by this script and is not signed;
what is checked is that the routine's own commits are signed by the routine key and touch nothing outside `routines/`.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from p14.store import ROOT
from p20 import records, routines, work

P20 = ROOT / "prototypes" / "p20-scheduler"
GIT_HOST = "GitHub (github.com), workflow service GitHub Actions, runner ubuntu-latest; a private scratch repository with no pre-receive hook"
REQUEST = "5c" * 32


def git(folder: Path, *args: str, key: Path | None = None, check: bool = True) -> str:
    env = os.environ | {"GIT_AUTHOR_NAME": "Operator", "GIT_AUTHOR_EMAIL": "op@factory.invalid", "GIT_COMMITTER_NAME": "Operator",
                        "GIT_COMMITTER_EMAIL": "op@factory.invalid", "GIT_CONFIG_GLOBAL": os.devnull}
    if key is not None:
        env["GIT_SSH_COMMAND"] = f"ssh -i {key} -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
    proc = subprocess.run(["git", *args], cwd=folder, env=env, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise SystemExit(f"git {' '.join(args[:2])} failed: {proc.stderr[:400]}")
    return proc.stdout.strip()


def fill(folder: Path, remote: str, key: Path) -> None:
    repo = folder / "checkout"
    shutil.rmtree(repo, ignore_errors=True)
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "--initial-branch=routines")
    (repo / ".github" / "workflows").mkdir(parents=True)
    shutil.copyfile(P20 / "workflows" / "routines.yml", repo / ".github" / "workflows" / "routines.yml")
    shutil.copyfile(P20 / "src" / "p20" / "routines.py", repo / "routines.py")
    policy = json.loads((P20 / "policy.json").read_text()) | {"reminders_s": [60, 60]}
    policy["self_test"]["interval_s"] = 120
    (repo / "policy.json").write_text(json.dumps(policy, indent=1))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "The routines workflow, its script and its policy (P20 scratch)")
    git(repo, "push", "-q", remote, "routines:routines", key=key)
    git(repo, "checkout", "-q", "--orphan", "work")
    git(repo, "rm", "-rq", "--cached", ".")
    for name in (".github", "routines.py", "policy.json"):
        target = repo / name
        shutil.rmtree(target) if target.is_dir() else target.unlink()
    now = int(time.time())
    files = {work.ROOT_FILE: json.dumps({"schema": "factory.work-root/1", "confirmation_seed": "scratch"}).encode() + b"\n",
             "tasks/t1.json": work.encode("task", id="t1", type="feature", origin="intake", of=""),
             "claims/t1/1.json": work.encode("claim", task="t1", n=1, holder="nobody-awake", expires=now + 30),
             f"waiting/{REQUEST}.json": work.encode("waiting", request=REQUEST, code="SCRA-TCH0", kind="release", operators=["operator"], expires=now + 86400),
             f"inbox/operator/{REQUEST}/0.json": work.encode("inbox", operator="operator", subject=REQUEST, kind="release", code="SCRA-TCH0",
                                                           command="factory confirm SCRA-TCH0", n=0),
             f"selftests/{'0' * 64}/1.json": work.encode("selftest", release="0" * 64, n=1, machine="scratch", result="passed", wall_s=74)}
    for name, data in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_bytes(data)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "A small work state for the routines to read (P20 scratch)")
    git(repo, "push", "-q", remote, "work:work", key=key)
    (folder / "filled.json").write_text(json.dumps({"at": now, "remote": remote, "work_tip": git(repo, "rev-parse", "work")}))
    print(f"pushed branches routines and work to {remote}")


def record(folder: Path, remote: str) -> dict:
    key = folder / "routine-key" / "routine"
    repo = folder / "checkout"
    git(repo, "fetch", "-q", remote, "+work:refs/remotes/host/work", key=key)
    filled = json.loads((folder / "filled.json").read_text())
    signers = folder / "allowed_signers"
    signers.write_text(f"routine@factory {' '.join((folder / 'routine-key' / 'routine.pub').read_text().split()[:2])}\n")
    commits = []
    for line in git(repo, "log", "--reverse", "--format=%H %ct %an", f"{filled['work_tip']}..refs/remotes/host/work").splitlines():
        sha, stamp, author = line.split(" ", 2)
        paths = git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", sha).split()
        signed = subprocess.run(["git", "-c", "gpg.format=ssh", "-c", f"gpg.ssh.allowedSignersFile={signers}", "verify-commit", sha], cwd=repo,
                                capture_output=True, env=os.environ | {"GIT_CONFIG_GLOBAL": os.devnull}).returncode == 0
        commits.append({"commit": sha, "time": int(stamp), "author": author, "signed_by_the_routine_key": signed, "paths": paths,
                        "only_under_routines": all(p.startswith("routines/") for p in paths)})
    runs = json.loads((folder / "runs.json").read_text()) if (folder / "runs.json").is_file() else []
    for run in runs:
        took = (datetime.fromisoformat(run["updatedAt"].replace("Z", "+00:00")) - datetime.fromisoformat(run["createdAt"].replace("Z", "+00:00"))).total_seconds()
        run["wall_s"], run["billed_minutes_at_most"] = took, max(1, math.ceil(took / 60))
    metrics = {"runs": runs, "billed_minutes_at_most": sum(r["billed_minutes_at_most"] for r in runs), "cap_minutes": 20,
               "billing_note": "minutes are the run's wall time rounded up; the job's own billed time is no more. G14 (rounding and drift) stays with P6",
               "routine_commits": commits, "every_routine_commit_signed": bool(commits) and all(c["signed_by_the_routine_key"] for c in commits),
               "every_routine_commit_under_routines": all(c["only_under_routines"] for c in commits),
               "routines": list(routines.ROUTINES), "write_identity": "a deploy key with write access; its private half is the repository secret FACTORY_ROUTINE_KEY"}
    path = records.write("routines-on-a-real-host", "workflow-runs", metrics, records.conditions(git_host=GIT_HOST, clock="real"))
    print(f"wrote {path}")
    print(json.dumps({k: v for k, v in metrics.items() if k != "runs"}, indent=1)[:2000])
    return metrics


if __name__ == "__main__":
    if sys.argv[1] == "--record":
        record(Path(sys.argv[2]), sys.argv[3])
    else:
        fill(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))
