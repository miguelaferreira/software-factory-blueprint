"""An entry in the operator's inbox in the work-state repository (docs/decisions/0113, 0110): what a second factory
sees when it fetches, and what `factory inbox` lists."""

from __future__ import annotations

from adapters.notifier.interface import Notice

REQUIREMENTS = (
    "a shared repository every operator's factory fetches, where a scheduler writer may add a record and nobody may change one",
)


class WorkInbox:
    name = "work-inbox"
    requirements = REQUIREMENTS

    def __init__(self, work):
        self.work = work  # p20.workstore.WorkBase

    def send(self, notice: Notice) -> bool:
        command = next((c for c in _commands() if c.format(code=notice.code) == notice.command), "")
        return bool(command) and self.work.tell(notice.operator, notice.subject, notice.kind, notice.code, command) >= 0


def _commands() -> tuple[str, ...]:
    from p20.work import COMMANDS
    return COMMANDS
