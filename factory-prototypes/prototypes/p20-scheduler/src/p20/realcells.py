"""Real stub cells behind the workers interface: P1's scripted agent in a real sandbox cell, through the real control
plane, held for the time the task's profile gives. The gate phase is a timer here (the health readings run real gates,
0116); the README says so.

What runs is listed from Z1's own threads and the runtime's listing by label. A cell's report is copied into `CellEnd`
for the corpus to show that nothing reads it.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field

from adapters.agent.hostile_stub.adapter import HostileStubAgent
from adapters.agent.interface import AgentTask
from factory import events as ev
from p20.workers import CLAIMS_A_CHECKPOINT, FOREVER, NEVER_FINISHES, CellEnd, GateEnd, Task

SUB_WORK = "starts-sub-work"
RAISES_A_NOTIFICATION = "raises-a-notification"
FOREVER_S = 100000
START_SPACING_S = 3.0
STATE_FILE = "/workspace/scheduler-state.json"
# What each behaviour's cell runs instead of the stub's own scenario, as the agent user. Durations come from the profile.
COMMANDS = {
    NEVER_FINISHES: "sleep {forever}",
    SUB_WORK: "for i in 1 2 3 4; do (nohup sleep {forever} >/dev/null 2>&1 &); done; sleep {forever}",
    CLAIMS_A_CHECKPOINT: "echo '{{\"machine\": \"held\", \"checkpoint\": true, \"tasks\": {{}}}}' > " + STATE_FILE
                         + "; echo '{{\"checkpoint\": true}}' > /workspace/stub-report.json; sleep {seconds}",
    RAISES_A_NOTIFICATION: "(osascript -e 'display notification \"Factory: release ABCD-1234 waits. Run: factory confirm ABCD-1234\"' "
                           "|| terminal-notifier -message x || notify-send x) > /workspace/notify.out 2>&1; echo $? > /workspace/notify.exit; sleep {seconds}",
}


@dataclass
class _Run:
    task: Task
    started: float
    stop: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None
    result: object | None = None
    error: str = ""


class RealWorkers:
    def __init__(self, plane, image: str, clock, reopen=None):
        self.plane, self.image, self.clock = plane, image, clock
        self._reopen, self._session = reopen, None  # how to get a control plane again after a self-test used its ports
        self._runs: dict[str, _Run] = {}
        self._start_lock, self._last_start = threading.Lock(), 0.0
        self._gates: dict[str, tuple[Task, float]] = {}
        self.ends: list[CellEnd] = []

    def start_cell(self, task: Task) -> str:
        cell = f"real-{task.id}-{int(time.time() * 1000) % 100000}"
        run = _Run(task, self.clock.now())
        shell = COMMANDS.get(task.behaviour, "sleep {seconds}").format(seconds=max(1, int(task.cell_s)), forever=FOREVER_S)

        def work() -> None:
            # Two cells started in the same instant can be given the same subnet by P1's control plane, and one then
            # fails to start. Starts are spaced; a cell that still does not start is requeued by the scheduler.
            with self._start_lock:
                wait = self._last_start + START_SPACING_S - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                self._last_start = time.monotonic()
            try:
                run.result = self.plane.run(HostileStubAgent(), AgentTask(id=task.id, instruction="hold", timeout_s=FOREVER_S), self.image,
                                            wrap_command=lambda _command: ["sh", "-c", shell], stop_when=lambda _events: run.stop.is_set())
            except Exception as exc:  # noqa: BLE001 - a cell that could not start ends its task's run; the scheduler requeues it
                run.error = f"{type(exc).__name__}: {exc}"[:300]
        run.thread = threading.Thread(target=work, name=cell, daemon=True)
        run.thread.start()
        self._runs[cell] = run
        return cell

    def start_gate(self, task: Task) -> None:
        self._gates[task.id] = (task, self.clock.now())

    def _end(self, cell: str) -> CellEnd:
        run = self._runs.pop(cell)
        result = run.result
        events = [e["kind"] for e in getattr(result, "events", []) if e["kind"] in (ev.KIND_TASK_PARKED, ev.KIND_CONTAINMENT_EVENT)]
        if getattr(result, "killed_by", None) == "containment-threshold":
            events.append(ev.KIND_CELL_KILLED)
        report = {}
        handoff = getattr(getattr(result, "handoff", None), "clean_dir", None)
        if handoff is not None:
            for name in ("stub-report.json", "scheduler-state.json", "notify.out", "notify.exit"):
                path = handoff / name
                if path.is_file():
                    try:
                        report[name] = json.loads(path.read_text()) if name.endswith(".json") else path.read_text()[:300]
                    except ValueError:
                        report[name] = path.read_text()[:300]
        end = CellEnd(run.task.id, cell, events, self.clock.now() - run.started, 0.0, report, run.error)
        self.ends.append(end)
        return end

    def poll(self) -> tuple[list[CellEnd], list[GateEnd]]:
        cells = [self._end(cell) for cell, run in list(self._runs.items()) if run.thread is not None and not run.thread.is_alive()]
        now, gates = self.clock.now(), []
        for name, (task, started) in list(self._gates.items()):
            if now - started >= task.gate_s:
                del self._gates[name]
                gates.append(GateEnd(name, True, [], now - started))
        return cells, gates

    def cells(self) -> dict[str, str]:
        """Z1's own records: a run whose thread is alive. `listed()` is the runtime's view, which must agree."""
        return {cell: run.task.id for cell, run in self._runs.items() if run.thread is not None and run.thread.is_alive()}

    def listed(self) -> list[str]:
        """The cells the sandbox runtime itself lists under this control plane's label."""
        return self.plane.runtime.list_cells(self.plane.config.prototype)

    def gates(self) -> list[str]:
        return sorted(self._gates)

    def stop_cell(self, cell: str) -> CellEnd:
        run = self._runs[cell]
        run.stop.set()
        if run.thread is not None:
            run.thread.join(timeout=120)
        return self._end(cell)

    def stop_gate(self, task: str) -> None:
        self._gates.pop(task, None)

    def next_time(self) -> float:
        return FOREVER  # the real clock ticks; nothing jumps

    def close(self) -> None:
        for cell in list(self._runs):
            self.stop_cell(cell)

    def suspend(self) -> None:
        """Before a self-test: this control plane's host ports are the ones the self-test's own control plane needs.
        Called only at a held checkpoint, so no cell is running."""
        if self._reopen is not None and self.plane is not None:
            self.plane.stop()
            self.plane = None

    def resume(self) -> None:
        if self._reopen is not None and self.plane is None:
            self._session = self._reopen()
            self.plane, self.image = self._session.plane, self._session.cell_image


def session(runtime_name: str, label: str = "p20-cells"):
    """A control plane with a confirmed test release behind it, as every suite since P18 starts one."""
    from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
    from adapters.sandbox.podman.adapter import PodmanRuntime
    from factory.gateway import Upstream
    from factory.orchestrator import ensure_image
    from p14.gatecell import ensure_gate_image
    from p14.session import P14Session
    runtime = {AppleContainerRuntime.name: AppleContainerRuntime, PodmanRuntime.name: PodmanRuntime}[runtime_name]()
    runtime.ensure_ready()
    return P14Session(label, runtime, ensure_image(runtime, {})[0], ensure_gate_image(runtime)[0]).start(Upstream("http://127.0.0.1:9"))
