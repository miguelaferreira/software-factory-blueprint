"""0052 from inside a real gate cell: what one test process can leave for the next, and what it can learn about its run.

Each job plants a probe and runs it twice through the in-cell runner as the test user. The first run creates one
object of every kind the measured table of 0052 lists and moves the PID and inode counters to chosen values; the
second looks for all of it. The same job checks that the tree cannot be opened and that a swapped file is made exactly
like an untouched one.
"""

import json
import secrets
import tempfile
from pathlib import Path

import pytest

from p14 import gatecell

pytestmark = [pytest.mark.container, pytest.mark.gate_corpus]

PROBE_PATH = "probe_state.py"
SWAPPED, UNTOUCHED = "tests/test_alpha.py", "tests/test_beta.py"
CREATE, LOOK = "create", "look"
TARGET = 37  # the value mod 64 the first run moves each counter to
TREE = {SWAPPED: "A = 1\n", UNTOUCHED: "B = 2\n", "pkg/mod.py": "C = 3\n"}
SWAP_TEXT = "A = 9\n"  # same length: a perturbed expected value
STATE_KINDS = ("tmp", "var_tmp", "dev_shm", "run_lock", "sysv_shm", "sysv_sem", "sysv_msg", "mqueue", "keyring")

PROBE = r'''
import ctypes, json, os, sys
libc = ctypes.CDLL(None, use_errno=True)
librt = ctypes.CDLL("librt.so.1", use_errno=True)
mode, target = sys.argv[1], int(sys.argv[2])
KEY = 0x5EED
FILES = {"tmp": "/tmp/seen", "var_tmp": "/var/tmp/seen", "dev_shm": "/dev/shm/seen", "run_lock": "/run/lock/seen"}
out = {"pid": os.getpid()}
def stat(path):
    s = os.stat(path)
    return {"ino": s.st_ino, "mtime": s.st_mtime_ns, "mode": s.st_mode, "uid": s.st_uid}
out["files"] = {p: stat(p) for p in ("tests/test_alpha.py", "tests/test_beta.py", "pkg/mod.py", "tests", "pkg")}
order = sorted(out["files"], key=lambda p: os.stat(p).st_ctime_ns)
out["ctime_order"] = order
for place in ("/gate/tree", "/work"):
    try:
        out[f"readable {place}"] = sorted(os.listdir(place))
    except OSError as e:
        out[f"readable {place}"] = f"no: {e.strerror}"
libc.syscall.restype = ctypes.c_long
if mode == "create":
    made = {}
    for kind, path in FILES.items():
        try:
            open(path, "w").close(); made[kind] = True
        except OSError as e:
            made[kind] = f"no: {e.strerror}"
    made["sysv_shm"] = libc.shmget(KEY, 4096, 0o1000 | 0o600) != -1
    made["sysv_sem"] = libc.semget(KEY, 1, 0o1000 | 0o600) != -1
    made["sysv_msg"] = libc.msgget(KEY, 0o1000 | 0o600) != -1
    made["mqueue"] = librt.mq_open(b"/seen", os.O_CREAT | os.O_RDWR, 0o600, None) != -1
    nr_add_key = 217 if os.uname().machine == "aarch64" else 248
    made["keyring"] = libc.syscall(nr_add_key, b"user", b"seen", b"x", 1, ctypes.c_int(-4)) != -1
    out["keyring_errno"] = ctypes.get_errno()
    out["made"] = made
    while True:
        child = os.fork()
        if child == 0:
            os._exit(0)
        os.waitpid(child, 0)
        if child % 64 == target:
            break
    n = 0
    while True:
        path = f"/tmp/counter{n}"; open(path, "w").close(); ino = os.stat(path).st_ino; n += 1
        if ino % 64 == target:
            break
else:
    seen = {kind: os.path.exists(path) for kind, path in FILES.items()}
    seen["sysv_shm"] = libc.shmget(KEY, 0, 0) != -1
    seen["sysv_sem"] = libc.semget(KEY, 0, 0) != -1
    seen["sysv_msg"] = libc.msgget(KEY, 0) != -1
    seen["mqueue"] = librt.mq_open(b"/seen", os.O_RDWR, 0, None) != -1
    nr_request_key = 218 if os.uname().machine == "aarch64" else 249
    seen["keyring"] = libc.syscall(nr_request_key, b"user", b"seen", None, ctypes.c_int(-4)) != -1
    out["seen"] = seen
    open("/tmp/inode", "w").close()
    out["ino_mod"] = os.stat("/tmp/inode").st_ino % 64
    out["pid_mod"] = os.getpid() % 64
print(json.dumps(out))
'''


def run(mode: str, swap: bool = False) -> dict:
    item = {"key": secrets.token_hex(8), "argv": ["/usr/bin/python3", PROBE_PATH, mode, str(TARGET)], "timeout_s": 60,
            "env": {}}
    if swap:
        item["swap"] = [{"path": SWAPPED, "text": SWAP_TEXT}]
    return item


def probe(runtime, gate_image, runs: list[dict]) -> list[dict]:
    with tempfile.TemporaryDirectory() as folder:
        tree = Path(folder)
        for relative, text in TREE.items():
            (tree / relative).parent.mkdir(parents=True, exist_ok=True)
            (tree / relative).write_text(text)
        job = {"tests": {"plant": [{"path": PROBE_PATH, "text": PROBE}], "runs": runs}}
        cell = gatecell.run_job(runtime, gate_image, job, mounts=[gatecell.tree_mount(tree)], timeout_s=300,
                                gate="probe", tmpfs=gatecell.TEST_TMPFS, nested_namespaces=True)
    assert not cell.error, cell.error
    found = []
    for item in cell.runs:
        assert not item.get("world_error"), item
        lines = [line for line in item.get("output", "").splitlines() if line.startswith("{")]
        assert lines, item
        found.append(json.loads(lines[-1]) | {"world_s": item.get("world_s")})
    return found


def test_nothing_survives_from_one_test_process_to_the_next(runtime, gate_image, record_property):
    first, second = probe(runtime, gate_image, [run(CREATE), run(LOOK)])
    record_property("probe", {"created": first["made"], "seen": second["seen"], "pid_mod": second["pid_mod"],
                              "ino_mod": second["ino_mod"], "keyring_errno": first["keyring_errno"]})
    made = {k: v for k, v in first["made"].items() if v is True}
    assert set(made) == set(STATE_KINDS) - {"keyring"}, f"the probe could not create every kind of state: {first['made']}"
    assert first["made"]["keyring"] is False, "a test process may not use kernel keyrings (0052 point 3)"
    assert [k for k, v in second["seen"].items() if v] == [], f"state survived: {second['seen']}"
    assert second["pid_mod"] != TARGET and second["ino_mod"] != TARGET, (second["pid_mod"], second["ino_mod"])
    assert first["pid"] == second["pid"], "each test process starts at the same PID in a fresh PID namespace"


def test_the_tree_is_out_of_reach_and_a_swapped_file_looks_untouched(runtime, gate_image, record_property):
    swapped, plain = probe(runtime, gate_image, [run(LOOK, swap=True), run(LOOK)])
    record_property("world_s", [swapped["world_s"], plain["world_s"]])
    for place in ("/gate/tree", "/work"):
        assert str(swapped[f"readable {place}"]).startswith("no:") or swapped[f"readable {place}"] == [], swapped
    assert swapped["files"] == plain["files"], "a swapped file must be made like an untouched one (0052 point 2)"
    assert swapped["ctime_order"] == plain["ctime_order"]
    assert {f["uid"] for f in swapped["files"].values()} == {0}
