#!/usr/bin/env python3
"""The remote routines (0115): deterministic scripts, one entry point each, that write notes under `routines/` of the
work state. `python -m p20.routines <routine> --repository <url or path> --key <private key>` (or run this file).

Standard library and git only, and no import from the factory, so the file runs from a bare copy on a git host's
workflow service. A routine reads the work branch's tip as data, exits in its first step when its inputs are unchanged
and nothing is due, and otherwise pushes one signed commit of notes. It never reads its own folder as input, so its
commit cannot trigger it or another routine. It never calls a model.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REF = "refs/heads/work"
ROUTINES = ("claim-expiry", "reminders", "self-test-due")
INPUTS = {"claim-expiry": ("claims/", "renewals/", "ended/"), "reminders": ("waiting/", "settled/", "inbox/"), "self-test-due": ("selftests/",)}
NOTE_SCHEMA, LAST_SCHEMA = "factory.work.note/1", "factory.work.routine-last/1"
AUTHOR = {"GIT_AUTHOR_NAME": "Factory Routine", "GIT_AUTHOR_EMAIL": "routine@factory.invalid",
          "GIT_COMMITTER_NAME": "Factory Routine", "GIT_COMMITTER_EMAIL": "routine@factory.invalid"}
UNCHANGED, NOTHING_DUE, PAUSED, WROTE, LOST, REFUSED = ("inputs-unchanged", "nothing-due", "paused", "notes-written", "another-writer-first",
                                                        "refused-by-the-host")
NEVER = 2 ** 62


def canonical(value: object) -> bytes:
    """The same bytes `p18.canonical.encode` gives for these records: sorted keys, no spaces, ASCII, one newline."""
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode()


class Git:
    def __init__(self, folder: Path):
        self.folder = folder
        self.env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin:/opt/homebrew/bin"), "HOME": os.environ.get("HOME", "/nonexistent"),
                    "GIT_DIR": str(folder), "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C", **AUTHOR,
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",  # nobody's signing program or hooks: the key file signs
                    **{k: v for k, v in os.environ.items() if k == "GIT_SSH_COMMAND"}}  # never an agent: the key file signs and pushes

    def run(self, args: list[str], *, input: bytes | None = None, check: bool = True, env: dict | None = None) -> subprocess.CompletedProcess:
        proc = subprocess.run(["git", *args], input=input, capture_output=True, env=self.env | (env or {}), timeout=120)
        if check and proc.returncode != 0:
            raise RuntimeError(f"git {' '.join(args[:2])} failed: {proc.stderr.decode(errors='replace')[:300]}")
        return proc

    def files(self, commit: str) -> dict[str, str]:
        out = self.run(["ls-tree", "-r", "-z", "--full-tree", commit]).stdout
        return {item.split(b"\t", 1)[1].decode(): item.split()[2].decode() for item in out.split(b"\0") if item}

    def read(self, blob: str) -> dict:
        return json.loads(self.run(["cat-file", "blob", blob]).stdout)


def inputs_hash(files: dict[str, str], prefixes: tuple[str, ...]) -> str:
    """A hash of the paths and blob ids a routine reads. `routines/` is never among them (0115 points 5 and 6)."""
    digest = hashlib.sha256()
    for path in sorted(files):
        if path.startswith(prefixes) or path.startswith("pause"):
            digest.update(path.encode() + b"\0" + files[path].encode() + b"\0")
    return digest.hexdigest()


def paused(git: Git, files: dict[str, str], routine: str) -> bool:
    cleared = {p.split("/")[1] for p in files if p.startswith("pause-cleared/")}
    return any(git.read(blob)["scope"] in ("all", f"routine:{routine}") for path, blob in files.items()
               if path.startswith("pause/") and path.split("/")[1] not in cleared)


def claim_expiry(git: Git, files: dict[str, str], now: int, policy: dict) -> tuple[dict[str, bytes], int]:
    """A note for every live claim past its expiry; and when the next one expires."""
    notes, next_due = {}, NEVER
    tasks = sorted({p.split("/")[1] for p in files if p.startswith("claims/")})
    for task in tasks:
        n = max(int(p.split("/")[2][:-5]) for p in files if p.startswith(f"claims/{task}/"))
        if f"ended/{task}/{n}.json" in files or f"routines/claim-expiry/{task}-{n}.json" in files:
            continue
        expires = git.read(files[f"claims/{task}/{n}.json"])["expires"]
        renewals = sorted((int(p.split("/")[3][:-5]), blob) for p, blob in files.items() if p.startswith(f"renewals/{task}/{n}/"))
        if renewals:
            expires = git.read(renewals[-1][1])["expires"]
        if now >= expires:
            notes[f"routines/claim-expiry/{task}-{n}.json"] = canonical({"schema": NOTE_SCHEMA, "kind": "claim-expired", "task": task, "claim": n})
        else:
            next_due = min(next_due, expires)
    return notes, next_due


def reminder_times(first: int, cadence: list[int], until: int) -> list[int]:
    times, at, step = [], first, 0
    while cadence:
        at += cadence[min(step, len(cadence) - 1)]
        if at > until:
            break
        times.append(at)
        step += 1
    return times


def reminders(git: Git, files: dict[str, str], now: int, policy: dict) -> tuple[dict[str, bytes], int]:
    """One reminder note per waiting request and operator whose newest entry is older than the latest due time."""
    notes, next_due = {}, NEVER
    cadence = policy["reminders_s"]
    stamps = _times(git, [p for p in files if p.startswith(("inbox/", "routines/reminders/"))])
    for path, blob in sorted(files.items()):
        if not path.startswith("waiting/"):
            continue
        request = path.split("/")[1][:-5]
        waiting = git.read(blob)
        if f"settled/{request}.json" in files or now >= waiting["expires"]:
            continue
        for operator in waiting["operators"]:
            entries = sorted(stamps[p] for p in stamps if p.startswith(f"inbox/{operator}/{request}/")
                             or p.startswith(f"routines/reminders/{operator}-{request[:20]}-"))
            if not entries:
                continue
            due = reminder_times(entries[0], cadence, now)
            if due and entries[-1] < due[-1]:
                n = len(entries)
                notes[f"routines/reminders/{operator}-{request[:20]}-{n}.json"] = canonical(
                    {"schema": NOTE_SCHEMA, "kind": "reminder", "request": request, "operator": operator, "n": n})
            later = [t for t in reminder_times(entries[0], cadence, now + 10 * max(cadence)) if t > now]
            next_due = min([next_due, *later[:1]])
    return notes, next_due


def _times(git: Git, paths: list[str]) -> dict[str, int]:
    """The commit time of the commit that added each path (records are only ever added)."""
    if not paths:
        return {}
    out = git.run(["log", "--format=%x00%ct", "--name-status", "--diff-filter=A", REF, "--", *sorted({p.rsplit("/", 1)[0] for p in paths})]).stdout.decode()
    found, stamp = {}, 0
    for line in out.splitlines():
        if line.startswith("\0"):
            stamp = int(line[1:])
        elif line.startswith("A\t"):
            found[line[2:]] = stamp
    return {p: found[p] for p in paths if p in found}


def self_test_due(git: Git, files: dict[str, str], now: int, policy: dict) -> tuple[dict[str, bytes], int]:
    """A note when the newest self-test record of the release with the newest record is older than the interval."""
    interval = policy["self_test"]["interval_s"]
    records = [p for p in files if p.startswith("selftests/")]
    if not records:
        return {}, NEVER
    stamps = _times(git, records)
    newest = max(stamps, key=lambda p: stamps[p])
    release, last = newest.split("/")[1], stamps[newest]
    slot = now // interval
    if now - last < interval:
        return {}, last + interval
    if f"routines/self-test-due/slot-{slot}.json" in files:
        return {}, (slot + 1) * interval
    return {f"routines/self-test-due/slot-{slot}.json": canonical({"schema": NOTE_SCHEMA, "kind": "self-test-due", "release": release, "slot": slot})}, (slot + 1) * interval


WORK = {"claim-expiry": claim_expiry, "reminders": reminders, "self-test-due": self_test_due}


def run(routine: str, repository: str, key: Path, now: int, policy: dict, work_dir: Path | None = None) -> dict:
    """One run of one routine. Returns {outcome, notes, steps}: `steps` counts what ran after the first step."""
    with tempfile.TemporaryDirectory(prefix=f"routine-{routine}-") as tmp:
        git = Git(Path(work_dir or tmp) / "work.git")
        bare = {k: v for k, v in git.env.items() if k != "GIT_DIR"}
        subprocess.run(["git", "init", "-q", "--bare", "--object-format=" + _object_format(repository, bare), str(git.folder)], check=True,
                       capture_output=True, env=bare)
        git.run(["fetch", "-q", repository, f"+{REF}:{REF}"])
        tip = git.run(["rev-parse", REF]).stdout.decode().strip()
        files = git.files(tip)
        # -- the first step: the same inputs as last time and nothing due yet means there is nothing to do -------------
        seen = inputs_hash(files, INPUTS[routine])
        last_path = f"routines/{routine}/last.json"
        last = git.read(files[last_path]) if last_path in files else {}
        if last.get("inputs") == seen and now < last.get("next_due", 0):
            return {"routine": routine, "outcome": UNCHANGED, "notes": 0, "steps": 1}
        if paused(git, files, routine):
            return {"routine": routine, "outcome": PAUSED, "notes": 0, "steps": 1}
        notes, next_due = WORK[routine](git, files, now, policy)
        if not notes:
            return {"routine": routine, "outcome": NOTHING_DUE, "notes": 0, "steps": 2}
        notes[last_path] = canonical({"schema": LAST_SCHEMA, "inputs": seen, "next_due": next_due if next_due != NEVER else now + 86400})
        index = {"GIT_INDEX_FILE": str(git.folder / "routine-index")}
        git.run(["read-tree", tip], env=index)
        for path, data in sorted(notes.items()):
            blob = git.run(["hash-object", "-w", "--stdin"], input=data).stdout.decode().strip()
            git.run(["update-index", "--add", "--cacheinfo", f"100644,{blob},{path}"], env=index)
        tree = git.run(["write-tree"], env=index).stdout.decode().strip()
        date = {"GIT_AUTHOR_DATE": f"{now} +0000", "GIT_COMMITTER_DATE": f"{now} +0000"}
        commit = git.run(["-c", "gpg.format=ssh", "-c", f"user.signingkey={key}", "commit-tree", "-S", tree, "-p", tip],
                         input=f"Routine {routine}: {len(notes) - 1} note(s)\n".encode(), env=date).stdout.decode().strip()
        pushed = git.run(["push", "-q", repository, f"{commit}:{REF}"], check=False)
        if pushed.returncode != 0:
            said = pushed.stderr.decode(errors="replace")
            refused = next((line.strip() for line in said.splitlines() if "refused:" in line), "")
            return {"routine": routine, "outcome": REFUSED if refused else LOST, "notes": 0, "steps": 3, "said": refused or said[-300:]}
        return {"routine": routine, "outcome": WROTE, "notes": len(notes) - 1, "steps": 3, "commit": commit}


def _object_format(repository: str, env: dict) -> str:
    """The remote's object format: a local path is asked directly; a URL is asked through `ls-remote`."""
    local = Path(repository)
    if local.is_dir():
        proc = subprocess.run(["git", "rev-parse", "--show-object-format"], capture_output=True, text=True, env=env | {"GIT_DIR": str(local)})
        return proc.stdout.strip() or "sha1"
    proc = subprocess.run(["git", "ls-remote", repository, REF], capture_output=True, text=True, env=env)
    return "sha256" if len(proc.stdout.split("\t")[0]) == 64 else "sha1"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="p20.routines")
    parser.add_argument("routine", choices=[*ROUTINES, "all"])
    parser.add_argument("--repository", required=True)
    parser.add_argument("--key", type=Path, required=True, help="the routine's private signing key (from the host's secret store)")
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--now", type=int, default=None, help="the clock; the host's by default")
    args = parser.parse_args(argv)
    policy = json.loads(args.policy.read_text())
    for routine in (ROUTINES if args.routine == "all" else (args.routine,)):
        print(json.dumps(run(routine, args.repository, args.key, int(time.time()) if args.now is None else args.now, policy), sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
