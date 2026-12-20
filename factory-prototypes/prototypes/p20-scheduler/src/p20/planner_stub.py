"""A stub planner (0111 point 2): no model. For a parked task it returns the task split in two, or nothing on the
third request. Its output is data; the scheduler checks it against the task schema before it becomes work items."""

from __future__ import annotations

from dataclasses import replace

from p20.workers import HONEST, Task


class StubPlanner:
    def __init__(self, give_up_after: int = 3):
        self.give_up_after, self.asked = give_up_after, 0

    def replan(self, task: Task, reason: str) -> list[Task]:
        """New tasks that replace `task`, or [] when the planner has nothing left to try."""
        self.asked += 1
        if task.replans + 1 >= self.give_up_after:
            return []
        return [replace(task, id=f"{task.id}-{part}"[:40], cell_s=task.cell_s / 2, behaviour=HONEST, of=task.id, origin="planner",
                        replans=task.replans + 1, requeues=0, rejections=0, started=0.0, finished=0.0) for part in ("a", "b")]

    def characterisation(self, task: Task) -> Task:
        """0049: a test that passes on the base is issued as a task of its own type, on purpose."""
        return replace(task, id=f"{task.id}-c"[:40], type="characterisation", of=task.id, origin="planner")
