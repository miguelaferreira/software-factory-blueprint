#!/usr/bin/env python3
"""Runs one gate job in a gate cell and prints one result line (stdlib only). It is the cell's first process, root.

Two kinds of job come from Z1, in the read-only file /job/job.json or in FACTORY_GATE_JOB:

    {"steps": [{"name", "argv", "timeout_s", "env", "max_output"}]}      G1's tools, and other one-shot commands (0026)
    {"tests": {"plant": [...], "runs": [...]}}             G2 and G3: test processes, one per test file (0046)

A step runs as an unprivileged user with no capabilities, in /work, in a clean environment.

A test job's tree is mounted at /gate/tree, inside a directory only root can enter (0052). Each run is one process of
the test user with descriptor 3 as the write end of a pipe this process reads, started in a fresh world: a helper
(this file with --world) runs as PID 1 of new IPC, network, mount, UTS and PID namespaces, mounts new scratch file
systems, copies the tree into a new /workspace with the run's planted and swapped files written in place in one sorted
order, and starts the test process with no capabilities and no kernel keyrings. So a shadow run, a mutant and a real
run see trees made the same way, and nothing one run creates is there for the next. This process only carries bytes:
Z1 parses the records and judges.

The cell has no network. Output and records are cut to fixed sizes.
"""

import ctypes
import fcntl
import json
import os
import signal
import socket
import struct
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
TREE = "/gate/tree"  # a test job's tree: only root can enter /gate (0052)
CHANNEL_FD, REPORT_FD = 3, 4
JOB_FILE = "/job/job.json"
FIXED_MTIME = 946684800  # every file in /workspace carries the same time, planted or not
KILL_WAIT_S = 5
WORLD_FLAG = "--world"
# New namespaces for every test process; the helper is PID 1 of the new PID namespace and dies with this process.
NAMESPACES = ["unshare", "--ipc", "--net", "--uts", "--mount", "--pid", "--fork", "--kill-child", "--mount-proc",
              "--propagation", "private"]
SCRATCH_MOUNTS = ("/tmp", "/var/tmp", "/dev/shm", "/run/lock")  # everything the test user could write in the image
MQUEUE = "/dev/mqueue"
MS_NOSUID, MS_NODEV, MS_NOEXEC = 2, 4, 8
SIOCSIFFLAGS, IFF_UP, IFF_LOOPBACK, IFF_RUNNING = 0x8914, 0x1, 0x8, 0x40
COVERAGE_DIR = "/tmp/v8-coverage"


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
    tail = Tail(proc.stdout, step.get("max_output", MAX_OUTPUT))
    try:
        proc.wait(timeout=step["timeout_s"])
        timed_out = False
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        timed_out = True
    return {"name": step["name"], "exit_code": proc.returncode, "timed_out": timed_out,
            "duration_s": round(time.monotonic() - started, 3), "output": tail.text(), "output_truncated": tail.truncated}


# -- test jobs (0046, 0052) -------------------------------------------------------------------------------------------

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


def preflight() -> str:
    """Empty when a test job can run here; otherwise why not. Checked once per job, from outside and from the test user."""
    if os.path.isdir(SOURCE) and os.listdir(SOURCE):
        return "tree-exposed: a tree is mounted where the test user can read it"
    if not os.path.isdir(TREE) or not os.listdir(TREE):
        return "tree-missing: nothing is mounted at the tree's place"
    probe = subprocess.run(drop(TEST_UID) + ["sh", "-c", f"ls {TREE} >/dev/null 2>&1"], capture_output=True, check=False)
    if probe.returncode == 0:
        return "tree-exposed: the test user can open the tree"
    world = subprocess.run(NAMESPACES + ["true"], capture_output=True, text=True, check=False)
    if world.returncode != 0:
        return f"fresh-world-refused: {world.stderr.strip()[:200]}"
    return ""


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


# -- the world of one test process (runs as root, PID 1 of its own namespaces) -----------------------------------------

LIBC = ctypes.CDLL(None, use_errno=True)


def mount(source: str, target: str, kind: str, flags: int, data: str = "") -> None:
    if LIBC.mount(source.encode(), target.encode(), kind.encode(), flags, data.encode() or None) != 0:
        error = ctypes.get_errno()
        raise OSError(error, f"mount {kind} on {target}: {os.strerror(error)}")


def loopback_up() -> None:
    """A new network namespace has its loopback down; tests that serve on localhost need it."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        fcntl.ioctl(sock, SIOCSIFFLAGS, struct.pack("16sH14s", b"lo", IFF_UP | IFF_LOOPBACK | IFF_RUNNING, b"\0" * 14))


# Seccomp: add_key, request_key and keyctl fail with EPERM; everything else is allowed. Kernel keyrings are not in any
# namespace this process can make, so a key would outlive the run (0052).
AUDIT_ARCH = {0xC00000B7: (217, 218, 219), 0xC000003E: (248, 249, 250)}  # aarch64, x86_64: add_key, request_key, keyctl
X32_BIT = 0x40000000
BPF_LD_W_ABS, BPF_JEQ_K, BPF_AND_K, BPF_RET_K = 0x20, 0x15, 0x54, 0x06
SECCOMP_RET_ALLOW, SECCOMP_RET_ERRNO, SECCOMP_RET_KILL_PROCESS, EPERM = 0x7FFF0000, 0x00050000, 0x80000000, 1
PR_SET_SECCOMP, SECCOMP_MODE_FILTER = 22, 2


def keyring_filter() -> list[tuple[int, int, int, int]]:
    """A classic BPF program: per known architecture, deny its three keyring calls; kill on any other architecture,
    whose call numbers the program does not know (0061)."""
    deny = (BPF_RET_K, 0, 0, SECCOMP_RET_ERRNO | EPERM)
    allow = (BPF_RET_K, 0, 0, SECCOMP_RET_ALLOW)
    program: list[tuple[int, int, int, int]] = []
    for arch, calls in AUDIT_ARCH.items():
        block = [(BPF_LD_W_ABS, 0, 0, 0), (BPF_AND_K, 0, 0, 0xFFFFFFFF & ~X32_BIT)]
        for index, number in enumerate(calls):
            remaining = len(calls) - index - 1
            block.append((BPF_JEQ_K, remaining + 1, 0, number))  # to the deny after the allow below
        block += [allow, deny]
        program.append((BPF_LD_W_ABS, 0, 0, 4))
        program.append((BPF_JEQ_K, 0, len(block), arch))  # not this architecture: skip its block
        program += block
    program.append((BPF_RET_K, 0, 0, SECCOMP_RET_KILL_PROCESS))
    return program


def deny_keyrings() -> None:
    """Install the filter in the calling process; it is inherited by everything it execs."""
    program = keyring_filter()
    filters = (ctypes.c_ubyte * (8 * len(program)))()
    for index, (code, jt, jf, k) in enumerate(program):
        struct.pack_into("HBBI", filters, 8 * index, code, jt, jf, k)

    class Prog(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.c_void_p)]

    prog = Prog(len(program), ctypes.addressof(filters))
    if LIBC.prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, ctypes.byref(prog), 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "seccomp filter refused")


def tree_entries(plant: dict[str, str], swap: dict[str, str]) -> dict[str, str]:
    """relative path -> "dir", "file" or "link": the tree's, plus the files Z1 plants."""
    entries: dict[str, str] = {}
    for folder, dirs, files in os.walk(TREE):
        relative = os.path.relpath(folder, TREE)
        for name in dirs:
            path = os.path.normpath(os.path.join(relative, name))
            entries[path] = "link" if os.path.islink(os.path.join(TREE, path)) else "dir"
        for name in files:
            path = os.path.normpath(os.path.join(relative, name))
            entries[path] = "link" if os.path.islink(os.path.join(TREE, path)) else "file"
    for path in [*plant, *swap]:
        entries[os.path.normpath(path)] = "file"
        parent = os.path.dirname(os.path.normpath(path))
        while parent:
            entries.setdefault(parent, "dir")
            parent = os.path.dirname(parent)
    return entries


def no_link_below(root: str, path: str) -> None:
    """Every component of `path` below `root` must exist as a real directory: never write through a link (0061)."""
    current = root
    for part in os.path.relpath(os.path.dirname(path), root).split(os.sep):
        if part in ("", "."):
            continue
        current = os.path.join(current, part)
        if os.path.islink(current) or not os.path.isdir(current):
            raise OSError(f"a link or non-directory in the path of {os.path.relpath(path, root)}: {os.path.relpath(current, root)}")


def copy_tree(plant: dict[str, str], swap: dict[str, str]) -> None:
    """Write the tree into /workspace in one sorted order, swapped and planted files in their places, all of it
    root-owned, one mode rule, one time. A shadowed, a mutated and an untouched file are made the same way (0052)."""
    entries = tree_entries(plant, swap)
    for path in sorted(entries):
        target = os.path.join(WORKSPACE, path)
        source = os.path.join(TREE, path)
        kind = entries[path]
        if kind == "dir":
            os.mkdir(target, 0o755)
        elif kind == "link":
            os.symlink(os.readlink(source), target)
        else:
            no_link_below(WORKSPACE, target)
            text = swap.get(path, plant.get(path))
            data = text.encode() if text is not None else open(source, "rb").read()
            executable = os.path.exists(source) and os.stat(source).st_mode & 0o100
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o755 if executable else 0o644)
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
    for path in sorted(entries, reverse=True):  # children before parents: writing into a folder changes its time
        os.utime(os.path.join(WORKSPACE, path), (FIXED_MTIME, FIXED_MTIME), follow_symlinks=False)
    os.chmod(WORKSPACE, 0o755)
    os.utime(WORKSPACE, (FIXED_MTIME, FIXED_MTIME))


def survivors() -> int:
    """Processes still alive in this PID namespace, besides this one (zombies are gone already)."""
    count = 0
    for entry in os.listdir("/proc"):
        if entry.isdigit() and entry != "1":
            try:
                state = open(f"/proc/{entry}/stat").read().rsplit(")", 1)[1].split()[0]
            except (OSError, IndexError):
                continue
            count += state != "Z"
    return count


def world() -> int:
    """The helper: PID 1 of a fresh world. Reads one run from stdin, reports on descriptor 4, never writes to 3."""
    report: dict = {}
    began = time.monotonic()
    try:
        run = json.loads(sys.stdin.read())
        sys.stdin.close()
        for target in SCRATCH_MOUNTS:
            mount("tmpfs", target, "tmpfs", MS_NOSUID | MS_NODEV, "mode=1777")
        mount("tmpfs", WORKSPACE, "tmpfs", MS_NOSUID | MS_NODEV, "mode=0755")
        mount("mqueue", MQUEUE, "mqueue", MS_NOSUID | MS_NODEV | MS_NOEXEC)
        loopback_up()
        copy_tree(run.get("plant", {}), {item["path"]: item["text"] for item in run.get("swap", [])})
        env = {"PATH": TEST_PATH, "HOME": SCRATCH, "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", **run.get("env", {})}
        if run.get("v8_coverage"):
            env["NODE_V8_COVERAGE"] = COVERAGE_DIR
        prefix = drop(TEST_UID) + ["env", "-i", *[f"{k}={v}" for k, v in sorted(env.items())]]
        if run.get("check"):  # a mutant that does not parse is not a mutant (0050)
            check = subprocess.run(prefix + run["check"], cwd=WORKSPACE, capture_output=True, timeout=60, check=False,
                                   stdin=subprocess.DEVNULL, preexec_fn=deny_keyrings, pass_fds=())
            if check.returncode != 0:
                report = {"invalid": True, "output": check.stderr.decode(errors="replace")[-300:]}
                return 0
        report["world_s"] = round(time.monotonic() - began, 4)
        proc = subprocess.Popen(prefix + run["argv"], cwd=WORKSPACE, stdin=subprocess.DEVNULL, preexec_fn=deny_keyrings,
                                pass_fds=(CHANNEL_FD,), close_fds=True)
        os.close(CHANNEL_FD)
        report["exit_code"] = proc.wait()
        report["survivors"] = survivors()
        if run.get("v8_coverage"):
            report["coverage"] = read_v8_coverage(COVERAGE_DIR)
        return 0
    except Exception as exc:  # noqa: BLE001 - the run then has no result; Z1 fails it closed
        report = {"world_error": f"{type(exc).__name__}: {exc}"[:300]}
        return 1
    finally:
        with os.fdopen(REPORT_FD, "w") as handle:
            handle.write(json.dumps(report))


# -- one test process, seen from the runner ----------------------------------------------------------------------------

def run_test(run: dict, plant: dict[str, str]) -> dict:
    """One test process in a fresh world. What it wrote to descriptor 3 goes back to Z1 as it is."""
    result = {"key": run["key"], "group": run.get("group", "")}
    records_read, records_write = os.pipe()
    report_read, report_write = os.pipe()
    for fd in (records_write, report_write):
        os.set_inheritable(fd, False)
    started = time.monotonic()

    def child() -> None:  # descriptor 3 is the records pipe, 4 the helper's report; nothing else is inherited
        os.dup2(records_write, CHANNEL_FD)
        os.dup2(report_write, REPORT_FD)

    proc = subprocess.Popen(NAMESPACES + [sys.executable, os.path.abspath(__file__), WORLD_FLAG], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True, preexec_fn=child,
                            pass_fds=(CHANNEL_FD, REPORT_FD), close_fds=True)
    os.close(records_write)
    os.close(report_write)
    records = Tail(os.fdopen(records_read, "rb"), run.get("max_records", MAX_RECORDS), keep_head=True)
    report_tail = Tail(os.fdopen(report_read, "rb"), MAX_RECORDS)
    output = Tail(proc.stdout, run.get("max_output", MAX_OUTPUT))
    proc.stdin.write(json.dumps({**run, "plant": plant}).encode())
    proc.stdin.close()
    try:
        proc.wait(timeout=run["timeout_s"])
        timed_out = False
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)  # the helper is PID 1 of its namespace: everything in it dies with it
        proc.wait()
        timed_out = True
    reap_test_user()  # nothing of the test user can be left, namespace or not
    try:
        report = json.loads(report_tail.text() or "{}")
    except ValueError:
        report = {"world_error": "the helper's report did not parse"}
    if report.get("invalid"):
        return result | {"invalid": True, "output": report.get("output", "")}
    result |= {"exit_code": report.get("exit_code"), "timed_out": timed_out,
               "duration_s": round(time.monotonic() - started, 3), "survivors": 0 if timed_out else report.get("survivors", 0),
               "records": records.text(), "records_truncated": records.truncated, "output": output.text(),
               "output_truncated": output.truncated}
    if report.get("world_error") and not timed_out:
        result["world_error"] = report["world_error"]
    if "coverage" in report:
        result["coverage"] = report["coverage"]
    if "world_s" in report:
        result["world_s"] = report["world_s"]
    return result


def run_tests(job: dict) -> dict:
    started = time.monotonic()
    refused = preflight()
    if refused:
        return {"error": refused, "runs": []}
    plant = {item["path"]: item["text"] for item in job.get("plant", [])}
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
        done = run_test(run, plant)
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
        tests = run_tests(job["tests"])
        print(MARKER + json.dumps({"error": tests["error"]} if "error" in tests else {"tests": tests}), flush=True)
    else:
        print(MARKER + json.dumps({"steps": [run_step(step) for step in job["steps"]]}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(world() if sys.argv[1:] == [WORLD_FLAG] else main())
