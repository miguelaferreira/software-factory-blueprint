#!/usr/bin/env python3
"""Runs one gate job in a gate cell and prints one result line (stdlib only). It is the cell's first process, root.

Two kinds of job come from Z1, in the read-only file /job/job.json or in FACTORY_GATE_JOB:

    {"steps": [{"name", "argv", "timeout_s", "env"}]}      G1's tools, and other one-shot commands (0026)
    {"tests": {"plant": [...], "runs": [...]}}             G2 and G3: test processes, one per test file (0046)

A step runs as an unprivileged user with no capabilities, in /work, in a clean environment.

A test job first copies the exported tree from /work to /workspace (a tmpfs), adds the files Z1 planted, and makes all
of it root-owned and read-only for everyone else. Then each run is one process of the test user with descriptor 3 as
the write end of a pipe this process reads. A run may swap files in for its duration (a shadow run, a mutant). Between
runs every process of the test user is killed and /tmp is emptied, so no run can leave anything for the next. This
process only carries bytes: Z1 parses the records and judges.

The cell has no network. Output and records are cut to fixed sizes.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time

MARKER = "FACTORY-GATE-RESULT "
UID = "1000"
TEST_UID = 1001  # the factory test user's uid in the agent's cell (shared/factory/test_command.py)
MAX_OUTPUT = 20000
MAX_RECORDS = 262144
PATH = "/usr/local/bin:/usr/bin:/bin"  # a step adds its tool environment itself (0044); nothing is baked into the image
TEST_PATH = "/usr/local/bin:/usr/bin:/bin"
SOURCE, WORKSPACE, SCRATCH = "/work", "/workspace", "/tmp"
CHANNEL_FD = 3
JOB_FILE = "/job/job.json"
FIXED_MTIME = 946684800  # every file in /workspace carries the same time, planted or not
KILL_WAIT_S = 5


def drop(uid: str | int) -> list[str]:
    return ["setpriv", f"--reuid={uid}", f"--regid={uid}", "--clear-groups", "--inh-caps=-all", "--bounding-set=-all",
            "--no-new-privs", "--"]


class Tail:
    """Keep the last `limit` bytes of a stream and count all of them: a process that prints without end must not fill the cell."""

    def __init__(self, stream, limit: int, keep_head: bool = False) -> None:
        self.kept, self.total, self.limit, self.keep_head = bytearray(), 0, limit, keep_head
        self.thread = threading.Thread(target=self._read, args=(stream,), daemon=True)
        self.thread.start()

    def _read(self, stream) -> None:
        while chunk := stream.read(65536):
            self.total += len(chunk)
            if self.keep_head:  # records: the first bytes are the ones that count; the rest is only counted
                self.kept += chunk[:max(0, self.limit - len(self.kept))]
                continue
            self.kept += chunk
            if len(self.kept) > 2 * self.limit:
                del self.kept[:-self.limit]

    def text(self) -> str:
        self.thread.join(KILL_WAIT_S)
        data = bytes(self.kept[:self.limit] if self.keep_head else self.kept[-self.limit:])
        return data.decode(errors="replace")

    @property
    def truncated(self) -> bool:
        return self.total > self.limit


def run_step(step: dict) -> dict:
    env = {"PATH": PATH, "HOME": "/tmp", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", **step.get("env", {})}
    argv = drop(UID) + ["env", "-i", *[f"{k}={v}" for k, v in sorted(env.items())], *step["argv"]]
    started = time.monotonic()
    proc = subprocess.Popen(argv, cwd=step.get("cwd", SOURCE), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            start_new_session=True)
    tail = Tail(proc.stdout, MAX_OUTPUT)
    try:
        proc.wait(timeout=step["timeout_s"])
        timed_out = False
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        timed_out = True
    return {"name": step["name"], "exit_code": proc.returncode, "timed_out": timed_out,
            "duration_s": round(time.monotonic() - started, 3), "output": tail.text(), "output_truncated": tail.truncated}


# -- test jobs (0046) ----------------------------------------------------------------------------------------------

def test_user_processes() -> list[int]:
    found = []
    for entry in os.listdir("/proc"):
        if entry.isdigit():
            try:
                if os.stat(f"/proc/{entry}").st_uid == TEST_UID:
                    found.append(int(entry))
            except OSError:
                pass
    return found


def reap_test_user() -> int:
    """Kill every process of the test user and wait until none is left. Returns how many there were (0032)."""
    alive = test_user_processes()
    deadline = time.monotonic() + KILL_WAIT_S
    while test_user_processes() and time.monotonic() < deadline:
        subprocess.run(drop(TEST_UID) + ["sh", "-c", "kill -9 -1"], capture_output=True, check=False)
        time.sleep(0.01)
    return len(alive)


def empty_scratch() -> None:
    for name in os.listdir(SCRATCH):
        path = os.path.join(SCRATCH, name)
        shutil.rmtree(path, ignore_errors=True) if os.path.isdir(path) and not os.path.islink(path) else os.unlink(path)


def seal(path: str) -> None:
    """Root-owned, not writable by anyone else, one timestamp."""
    if os.path.islink(path):
        return
    os.chown(path, 0, 0)
    mode = os.stat(path).st_mode
    os.chmod(path, 0o755 if os.path.isdir(path) or mode & 0o100 else 0o644)
    os.utime(path, (FIXED_MTIME, FIXED_MTIME))


def write_file(relative: str, text: str) -> None:
    path = os.path.join(WORKSPACE, relative)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    seal(path)
    seal(os.path.dirname(path))


def prepare(plant: list[dict]) -> None:
    shutil.copytree(SOURCE, WORKSPACE, symlinks=True, dirs_exist_ok=True)
    for item in plant:
        write_file(item["path"], item["text"])
    for folder, dirs, files in os.walk(WORKSPACE):
        for name in [*dirs, *files]:
            seal(os.path.join(folder, name))
    seal(WORKSPACE)


def read_v8_coverage(folder: str) -> list[dict]:
    """Node's NODE_V8_COVERAGE files as {file, lines}: lines of files below /workspace that ran. Advisory (0050)."""
    found: dict[str, set[int]] = {}
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        for script in data.get("result", []):
            url = script.get("url", "")
            if not url.startswith(f"file://{WORKSPACE}/"):
                continue
            path = url[len("file://"):]
            try:
                with open(path, encoding="utf-8") as handle:
                    source = handle.read()
            except OSError:
                continue
            ran = bytearray(len(source) + 1)
            ranges = sorted((r for f in script.get("functions", []) for r in f.get("ranges", [])),
                            key=lambda r: (r["startOffset"], -r["endOffset"]))
            for item in ranges:  # outer ranges first, so an inner range with another count overrides its part
                value = 1 if item.get("count", 0) > 0 else 0
                ran[item["startOffset"]:item["endOffset"]] = bytes([value]) * (item["endOffset"] - item["startOffset"])
            lines, offset = found.setdefault(path[len(WORKSPACE) + 1:], set()), 0
            for number, line in enumerate(source.splitlines(keepends=True), 1):
                if line.strip() and any(ran[offset:offset + len(line.rstrip())]):
                    lines.add(number)
                offset += len(line)
    return [{"file": name, "lines": sorted(lines)} for name, lines in sorted(found.items())]


def run_test(run: dict) -> dict:
    """One test process. What it wrote to descriptor 3 goes back to Z1 as it is."""
    result = {"key": run["key"], "group": run.get("group", "")}
    swapped: dict[str, str | None] = {}
    for item in run.get("swap", []):
        path = os.path.join(WORKSPACE, item["path"])
        swapped[item["path"]] = open(path, encoding="utf-8", newline="").read() if os.path.exists(path) else None
        write_file(item["path"], item["text"])
    try:
        empty_scratch()
        env = {"PATH": TEST_PATH, "HOME": SCRATCH, "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", **run.get("env", {})}
        coverage_dir = os.path.join(SCRATCH, "v8-coverage") if run.get("v8_coverage") else ""
        if coverage_dir:
            env["NODE_V8_COVERAGE"] = coverage_dir
        prefix = drop(TEST_UID) + ["env", "-i", *[f"{k}={v}" for k, v in sorted(env.items())]]
        if run.get("check"):  # a mutant that does not parse is not a mutant (0050)
            check = subprocess.run(prefix + run["check"], cwd=WORKSPACE, capture_output=True, timeout=60, check=False)
            if check.returncode != 0:
                return result | {"invalid": True, "output": check.stderr.decode(errors="replace")[-300:]}
        read_end, write_end = os.pipe()
        os.set_inheritable(write_end, False)
        started = time.monotonic()

        def child() -> None:  # descriptor 3 in the child is the pipe; nothing else is inherited
            os.dup2(write_end, CHANNEL_FD)

        proc = subprocess.Popen(prefix + run["argv"], cwd=WORKSPACE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                start_new_session=True, preexec_fn=child, pass_fds=(CHANNEL_FD,), close_fds=True)
        os.close(write_end)
        records = Tail(os.fdopen(read_end, "rb"), run.get("max_records", MAX_RECORDS), keep_head=True)
        output = Tail(proc.stdout, run.get("max_output", MAX_OUTPUT))
        try:
            proc.wait(timeout=run["timeout_s"])
            timed_out = False
        except subprocess.TimeoutExpired:
            timed_out = True
        survivors = reap_test_user()  # every writer of the pipe is gone after this, so the reader sees its end
        proc.wait()
        result |= {"exit_code": proc.returncode, "timed_out": timed_out, "duration_s": round(time.monotonic() - started, 3),
                   "survivors": 0 if timed_out else survivors, "records": records.text(),
                   "records_truncated": records.truncated, "output": output.text(), "output_truncated": output.truncated}
        if coverage_dir:
            result["coverage"] = read_v8_coverage(coverage_dir)
        return result
    finally:
        for relative, text in swapped.items():
            if text is None:
                os.unlink(os.path.join(WORKSPACE, relative))
            else:
                write_file(relative, text)


def run_tests(job: dict) -> dict:
    started = time.monotonic()
    prepare(job.get("plant", []))
    prepared = round(time.monotonic() - started, 3)
    results, stopped = [], set()
    budget = job.get("budget_s")
    for run in job["runs"]:
        group = run.get("group", "")
        if budget is not None and time.monotonic() - started > budget and group not in stopped:
            stopped.add(group or run["key"])  # out of time (0050): what has not started does not start
            results.append({"key": run["key"], "group": group, "skipped": True, "budget": True})
            continue
        if group and group in stopped:
            results.append({"key": run["key"], "group": group, "skipped": True})
            continue
        done = run_test(run)
        results.append(done)
        if group and run.get("stop_group_on_fail") and (done.get("invalid") or done.get("timed_out") or done.get("exit_code")):
            stopped.add(group)
    return {"runs": results, "prepare_s": prepared}


def main() -> int:
    if os.path.exists(JOB_FILE):  # a job with planted files and mutants is too large for an environment variable
        info = os.stat(JOB_FILE)
        if info.st_mode & 0o077 or info.st_uid == TEST_UID:  # nonces and planted tests: not for the test user's eyes
            print(MARKER + json.dumps({"error": "job-file-exposed"}), flush=True)
            return 1
        with open(JOB_FILE, encoding="utf-8") as handle:
            job = json.load(handle)
        if job.get("build"):  # a build cell (0044): same image, another program
            os.execv(sys.executable, [sys.executable, "/factory/bin/env_build.py"])
    else:
        job = json.loads(os.environ["FACTORY_GATE_JOB"])
    if "tests" in job:
        print(MARKER + json.dumps({"tests": run_tests(job["tests"])}), flush=True)
    else:
        print(MARKER + json.dumps({"steps": [run_step(step) for step in job["steps"]]}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
