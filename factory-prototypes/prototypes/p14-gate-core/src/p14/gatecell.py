"""Run one gate job in a gate cell: no agent, no network, nothing writable but a tmpfs.

A gate cell is the sandbox runtime's cell on `none` for its network, so it has no interface but
loopback. Z1 hands it a job (commands), a read-only tree at /work and, for G1, the gate store
read-only at /store; it prints one result line and ends. Whatever happens, the cell is killed and
removed afterwards, and a cell that does not end in time, or ends without a result line, gives no
result at all: the caller treats that as a failure.
"""

from __future__ import annotations

import json
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path

from adapters.sandbox.interface import LABEL_KEY, NETWORK_NONE, STATE_RUNNING, CellSpec, Mount, SandboxRuntime

GATE_IMAGE_NAME = "factory-p14-gate"
GATE_CONTEXT = Path(__file__).resolve().parents[4] / "shared"
GATE_CONTAINERFILE = GATE_CONTEXT / "gate" / "Containerfile"
MARKER = "FACTORY-GATE-RESULT "
POLL_S = 0.1
WORK_TARGET, STORE_TARGET = "/work", "/store"


@dataclass
class CellRun:
    steps: list[dict] = field(default_factory=list)
    started_s: float = 0.0  # from asking the runtime to start the cell until it was running
    wall_s: float = 0.0  # the whole life of the cell, removal included
    timed_out: bool = False
    error: str = ""


def gate_image_tag() -> str:
    import hashlib
    digest = hashlib.sha256()
    for path in sorted((GATE_CONTEXT / "gate").rglob("*")):
        if path.is_file():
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


def run_job(runtime: SandboxRuntime, image: str, steps: list[dict], work: Path, *, store: Path | None, timeout_s: float,
            gate: str, cpus: int = 2, memory: str = "2g") -> CellRun:
    name = f"fpg-{secrets.token_hex(4)}"
    mounts = [Mount(str(work), WORK_TARGET, read_only=True)]
    if store is not None:
        mounts.append(Mount(str(store), STORE_TARGET, read_only=True))
    spec = CellSpec(name=name, image=image, network=NETWORK_NONE, command=[], mounts=mounts, tmpfs=["/tmp"],
                    env={"FACTORY_GATE_JOB": json.dumps({"steps": steps})}, dns=None, cpus=cpus, memory=memory,
                    labels={LABEL_KEY: "p14", "factory.gate": gate})
    run = CellRun()
    began = time.monotonic()
    try:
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
            run.steps = json.loads(lines[0][len(MARKER):])["steps"]
    except Exception as exc:  # noqa: BLE001 - any failure to run is a failure of the gate, never a pass
        run.error = f"{type(exc).__name__}: {exc}"[:400]
    finally:
        runtime.kill(name)
        runtime.remove(name)
        run.wall_s = time.monotonic() - began
    return run
