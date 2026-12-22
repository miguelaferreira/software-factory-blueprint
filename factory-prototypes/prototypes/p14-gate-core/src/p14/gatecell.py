"""Run one gate job in a gate cell: no agent, no network, nothing writable but tmpfs.

A gate cell is the sandbox runtime's cell on `none` for its network, so it has no interface but
loopback. Z1 hands it a job in a file only root can read, a read-only tree at /work and whatever
else the gate needs mounted read-only (the gate store, the tool and dependency environments, 0044);
it prints one result line and ends. Whatever happens, the cell is killed and removed afterwards, and
a cell that does not end in time, or ends without a result line, gives no result at all: the caller
treats that as a failure.

A build cell (0044) is the same thing with a route to the registry mirror (0144) and a writable output mount, and no tree.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from adapters.sandbox.interface import LABEL_KEY, NETWORK_NONE, STATE_RUNNING, CellSpec, Mount, SandboxRuntime

GATE_IMAGE_NAME = "factory-gate"
GATE_CONTEXT = Path(__file__).resolve().parents[4] / "shared"
GATE_CONTAINERFILE = GATE_CONTEXT / "gate" / "Containerfile"
HARNESS_DIR = GATE_CONTEXT / "gate" / "harness"
MARKER = "FACTORY-GATE-RESULT "
POLL_S = 0.05
WORK_TARGET, STORE_TARGET, JOB_TARGET, HARNESS_TARGET = "/work", "/store", "/job", "/factory/harness"
TREE_TARGET = "/gate/tree"  # a test job's tree: inside a directory only root can enter (0052)
JOB_FILE = "job.json"
TEST_TMPFS = ("/tmp",)  # each test process gets its own /workspace and scratch mounts (0052)
LABEL = "gate"


@dataclass
class CellRun:
    result: dict = field(default_factory=dict)  # what the in-cell runner printed, parsed
    started_s: float = 0.0  # from asking the runtime to start the cell until it was running
    wall_s: float = 0.0  # the whole life of the cell, removal included
    timed_out: bool = False
    error: str = ""

    @property
    def steps(self) -> list[dict]:
        return self.result.get("steps", [])

    @property
    def runs(self) -> list[dict]:
        return self.result.get("tests", {}).get("runs", [])


def gate_image_tag() -> str:
    digest = hashlib.sha256()
    for path in sorted((GATE_CONTEXT / "gate").rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            digest.update(path.relative_to(GATE_CONTEXT).as_posix().encode() + path.read_bytes())
    return f"{GATE_IMAGE_NAME}:{digest.hexdigest()[:12]}"


def ensure_gate_image(runtime: SandboxRuntime) -> tuple[str, float | None]:
    from factory import cell_bom
    tag = gate_image_tag()
    if runtime.image_exists(tag):
        return tag, None
    started = time.monotonic()
    args = {k: v for k, v in cell_bom.build_args().items() if k == "SOURCE_DATE_EPOCH"}
    runtime.build_image(str(GATE_CONTEXT), str(GATE_CONTAINERFILE), tag, args)
    return tag, round(time.monotonic() - started, 1)


def run_job(runtime: SandboxRuntime, image: str, job: dict, *, mounts: list[Mount], timeout_s: float, gate: str,
            network: str = NETWORK_NONE, tmpfs: tuple[str, ...] = ("/tmp",), cpus: int = 2, memory: str = "2g",
            nested_namespaces: bool = False) -> CellRun:
    """Start a cell for `job`, wait for its one result line, and remove it. The job travels in a file of mode 0600 in
    a directory of its own: it can hold nonces and planted tests, which the test user in the cell must not read."""
    name = f"fpg-{secrets.token_hex(4)}"
    job_dir = Path(tempfile.mkdtemp(prefix="gate-job-"))
    run = CellRun()
    began = time.monotonic()
    try:
        job_dir.chmod(0o700)
        (job_dir / JOB_FILE).touch(mode=0o600)
        (job_dir / JOB_FILE).write_text(json.dumps(job))
        spec = CellSpec(name=name, image=image, network=network, command=[], tmpfs=list(tmpfs), env={}, dns=None,
                        mounts=[*mounts, Mount(str(job_dir), JOB_TARGET, read_only=True)], cpus=cpus, memory=memory,
                        labels={LABEL_KEY: LABEL, "factory.gate": gate}, nested_namespaces=nested_namespaces)
        runtime.start_cell(spec)
        run.started_s = time.monotonic() - began
        while runtime.state(name) == STATE_RUNNING:
            if time.monotonic() - began > timeout_s:
                run.timed_out = True
                break
            time.sleep(POLL_S)
        logs = runtime.logs(name)
        lines = [line for line in logs.splitlines() if line.startswith(MARKER)]
        if run.timed_out:
            run.error = f"the gate cell did not finish in {timeout_s} s"
        elif len(lines) != 1:
            run.error = f"the gate cell printed {len(lines)} result lines: {logs[-300:]}"
        else:
            run.result = json.loads(lines[0][len(MARKER):])
            if run.result.get("error"):  # the runner refused the job (a tree it could not hide, no fresh world)
                run.error = str(run.result["error"])[:400]
    except Exception as exc:  # noqa: BLE001 - any failure to run is a failure of the gate, never a pass
        run.error = f"{type(exc).__name__}: {exc}"[:400]
    finally:
        runtime.kill(name)
        runtime.remove(name)
        shutil.rmtree(job_dir, ignore_errors=True)
        run.wall_s = time.monotonic() - began
    return run


def work_mount(work: Path) -> Mount:
    return Mount(str(work), WORK_TARGET, read_only=True)


def tree_mount(work: Path) -> Mount:
    """A test job's tree, where only the runner can read it (0052)."""
    return Mount(str(work), TREE_TARGET, read_only=True)
