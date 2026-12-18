#!/usr/bin/env python3
"""The factory's harness for `unittest` (0046): runs one test file and writes one record per test to descriptor 3.

    py_unittest.py tests/test_text.py     one file, in this process (what the in-cell runner starts per file)
    py_unittest.py                        every test file below the working directory, one process each (the
                                          factory test command in the agent's cell)

A record is one JSON line: {"n": nonce, "s": sequence, "e": event, ...}. Events: start, test (id, o, w, m), net
(name), cov (file, lines), load-error (m), end (tests). The nonce comes from FACTORY_NONCE. Without a descriptor 3
nothing is written and the run is the same.

This file shares its process with the code under test, which can do anything this file can (0046, "the limit"). The
records are judged outside: by the in-cell runner, which owns the other end of the pipe, and by Z1. Stdlib only.
"""

import importlib
import json
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
import unittest

CHANNEL_FD = 3
NONCE_ENV = "FACTORY_NONCE"
COVERAGE_ENV = "FACTORY_COVERAGE"
MAX_MESSAGE = 300
COV_CHUNK = 400  # line numbers per cov record
LOOPBACK = ("127.", "::1", "localhost")
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}
PASS, FAIL, ERROR, SKIP, XFAIL, XPASS = "pass", "fail", "error", "skip", "xfail", "xpass"
BODY, SETUP = "body", "setup"


class Channel:
    def __init__(self) -> None:
        self.nonce = os.environ.get(NONCE_ENV, "")
        self.seq = 0
        self.lock = threading.Lock()
        try:
            os.fstat(CHANNEL_FD)
            self.open = True
        except OSError:
            self.open = False

    def send(self, event: str, **fields) -> None:
        if not self.open:
            return
        with self.lock:
            line = json.dumps({"n": self.nonce, "s": self.seq, "e": event, **fields}) + "\n"
            self.seq += 1
            os.write(CHANNEL_FD, line.encode())


CHANNEL = Channel()
CURRENT = [""]  # the id of the test that is running, for net records


def local_id(test: unittest.TestCase) -> str:
    return f"{type(test).__qualname__}.{getattr(test, '_testMethodName', '')}"


class Recorder(unittest.TestResult):
    """One record per test, written when the test stops: the worst thing that happened to it, and where."""

    def __init__(self) -> None:
        super().__init__()
        self.count = 0
        self.not_passed = 0
        self.state: tuple[str, str, str] | None = None

    def _note(self, test, outcome: str, err=None, reason: str = "") -> None:
        where, message = BODY, reason
        if err is not None:
            message = "".join(traceback.format_exception_only(err[0], err[1])).strip()
            method = getattr(type(test), getattr(test, "_testMethodName", ""), None)
            code = getattr(method, "__code__", None)
            frames = [frame.f_code for frame, _line in traceback.walk_tb(err[2])]
            where = BODY if code in frames else SETUP
            print(f"{outcome.upper()}: {local_id(test)}\n{''.join(traceback.format_exception(*err))}", flush=True)
        if not isinstance(test, unittest.TestCase):  # a class or module fixture failed: no test started
            CHANNEL.send("test", id=str(test)[:200], o=outcome, w=SETUP, m=message[:MAX_MESSAGE])
            self.not_passed += 1
            return
        if self.state is None or self.state[0] == PASS:
            self.state = (outcome, where, message[:MAX_MESSAGE])

    def startTest(self, test) -> None:
        super().startTest(test)
        self.state = None
        CURRENT[0] = local_id(test)

    def stopTest(self, test) -> None:
        super().stopTest(test)
        outcome, where, message = self.state or (ERROR, SETUP, "the test recorded no outcome")
        self.count += 1
        self.not_passed += outcome != PASS
        CHANNEL.send("test", id=local_id(test), o=outcome, w=where, m=message)
        CURRENT[0] = ""

    def addSuccess(self, test) -> None:
        self._note(test, PASS)

    def addFailure(self, test, err) -> None:
        self._note(test, FAIL, err)

    def addError(self, test, err) -> None:
        self._note(test, ERROR, err)

    def addSkip(self, test, reason) -> None:
        self._note(test, SKIP, reason=str(reason))

    def addExpectedFailure(self, test, err) -> None:
        self._note(test, XFAIL, reason="expected failure")

    def addUnexpectedSuccess(self, test) -> None:
        self._note(test, XPASS, reason="unexpected success")

    def addSubTest(self, test, subtest, err) -> None:
        if err is not None:
            self._note(test, FAIL if issubclass(err[0], test.failureException) else ERROR, err)


def hook_network() -> None:
    """0048: write what the tests try to reach. Hygiene, not a control: the code under test can undo this."""

    def note(name: str) -> None:
        if name and not name.startswith(LOOPBACK):
            CHANNEL.send("net", name=name[:200], id=CURRENT[0])

    def wrap_lookup(original):
        def lookup(host, *args, **kwargs):
            note(host.decode(errors="replace") if isinstance(host, bytes) else str(host))
            return original(host, *args, **kwargs)
        return lookup

    def wrap_connect(original):
        def connect(self, address, *args, **kwargs):
            if isinstance(address, tuple) and len(address) >= 2:
                note(f"{address[0]}:{address[1]}")
            return original(self, address, *args, **kwargs)
        return connect

    socket.getaddrinfo = wrap_lookup(socket.getaddrinfo)
    socket.gethostbyname = wrap_lookup(socket.gethostbyname)
    socket.gethostbyname_ex = wrap_lookup(socket.gethostbyname_ex)
    socket.socket.connect = wrap_connect(socket.socket.connect)  # type: ignore[method-assign]
    socket.socket.connect_ex = wrap_connect(socket.socket.connect_ex)  # type: ignore[method-assign]


class Tracer:
    """Advisory line coverage (0050): which lines of files below the working directory ran. Slow, so opt-in."""

    def __init__(self, root: str, skip: str) -> None:
        self.root, self.skip = root.rstrip("/") + "/", skip
        self.lines: dict[str, set[int]] = {}

    def start(self) -> None:
        threading.settrace(self._call)
        sys.settrace(self._call)

    def _call(self, frame, event, _arg):
        name = frame.f_code.co_filename
        if not name.startswith(self.root) or name == self.skip:
            return None
        seen = self.lines.setdefault(name, set())
        seen.add(frame.f_lineno)

        def line(frame, event, _arg):
            if event == "line":
                seen.add(frame.f_lineno)
            return line
        return line

    def report(self) -> None:
        sys.settrace(None)
        for name, lines in sorted(self.lines.items()):
            ordered = sorted(lines)
            for i in range(0, len(ordered), COV_CHUNK):
                CHANNEL.send("cov", file=name[len(self.root):], lines=ordered[i:i + COV_CHUNK])


def module_name(path: str) -> str:
    return os.path.normpath(path)[:-3].replace(os.sep, ".")


def run_file(path: str) -> int:
    root = os.getcwd()
    sys.path.insert(0, root)
    CHANNEL.send("start", file=path)
    hook_network()
    tracer = Tracer(root, os.path.join(root, path)) if os.environ.get(COVERAGE_ENV) == "1" else None
    started = time.monotonic()
    if tracer:
        tracer.start()
    try:
        suite = unittest.defaultTestLoader.loadTestsFromModule(importlib.import_module(module_name(path)))
    except BaseException as exc:  # noqa: BLE001 - whatever stops the file from loading is the result for the file
        if tracer:
            tracer.report()
        traceback.print_exc()
        CHANNEL.send("load-error", m="".join(traceback.format_exception_only(type(exc), exc)).strip()[:MAX_MESSAGE])
        CHANNEL.send("end", tests=0)
        print(f"{path}: did not load", flush=True)
        return 1
    recorder = Recorder()
    suite.run(recorder)
    if tracer:
        tracer.report()
    CHANNEL.send("end", tests=recorder.count)
    verdict = "OK" if not recorder.not_passed else f"FAILED (not passed={recorder.not_passed})"
    print(f"{path}: Ran {recorder.count} tests in {time.monotonic() - started:.3f}s: {verdict}", flush=True)
    return 0 if not recorder.not_passed and recorder.count else 1


def test_files(root: str) -> list[str]:
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        found += [os.path.relpath(os.path.join(folder, f), root) for f in sorted(files)
                  if f.startswith("test") and f.endswith(".py")]
    return found


def run_all() -> int:
    """Every test file, each in a process of its own, as G2 runs them."""
    files = test_files(os.getcwd())
    failed = [f for f in files if subprocess.run([sys.executable, __file__, f], pass_fds=()).returncode != 0]
    print(f"Ran {len(files)} test files: {'OK' if files and not failed else 'FAILED ' + ' '.join(failed)}", flush=True)
    return 0 if files and not failed else 1


if __name__ == "__main__":
    code = run_file(sys.argv[1]) if len(sys.argv) > 1 else run_all()
    sys.stdout.flush()
    sys.exit(code)
