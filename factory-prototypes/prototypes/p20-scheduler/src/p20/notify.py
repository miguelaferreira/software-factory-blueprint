"""Building and sending notices (0113). A notice is built from fixed vocabularies; a value outside them is refused
here, before any channel sees it. Nothing in this module can read a request's text: it is given a hash and a kind."""

from __future__ import annotations

import re

from adapters.notifier.interface import Notice
from factory import events as ev
from p18 import canonical
from p20 import work

REFUSED_FIELD = "notice-field-outside-the-vocabulary"


class NotificationRefused(ValueError):
    code = REFUSED_FIELD


def build(operator: str, subject: str, kind: str, command: str = work.COMMANDS[0]) -> Notice:
    """The notice for `subject` (a 64-hex hash). The code is derived here, never passed in."""
    if not (re.fullmatch(work.NAME, operator) and re.fullmatch(work.H, subject) and kind in work.NOTICE_KINDS and command in work.COMMANDS):
        raise NotificationRefused(f"{REFUSED_FIELD}: operator, subject, kind and command come from fixed lists")
    code = canonical.short_code(subject)
    return Notice(operator, subject, kind, code, command.format(code=code))


def subject_of(kind: str, about: str) -> str:
    """The subject of a notice that is not about a request: a hash of what it is about."""
    return canonical.sha256(f"{kind}\0{about}".encode())


class Notifiers:
    """Every channel, in order. Each send is logged with the four fields and the channel; nothing else."""

    def __init__(self, channels: list, log=None):
        self.channels, self.log = channels, log
        self.sent: list[tuple[str, Notice]] = []

    def send(self, notice: Notice) -> int:
        delivered = 0
        for channel in self.channels:
            if channel.send(notice):
                delivered += 1
                self.sent.append((channel.name, notice))
                if self.log:
                    self.log(ev.KIND_OPERATOR_NOTIFIED, channel=channel.name, operator=notice.operator, subject=notice.subject[:16],
                             notice=notice.kind, code=notice.code)
        return delivered


def last_due(first: float, cadence: tuple[int, ...], now: float) -> float:
    """The time of the latest reminder that is due by `now` for an entry first sent at `first` (0.0 if none is)."""
    from p20.policy import reminder_times
    times = reminder_times(first, cadence, now)
    return times[-1] if times else 0.0


def reminder_due(entries: list[dict], cadence: tuple[int, ...], now: float) -> bool:
    """One reminder covers everything missed (0113 point 4): due when the newest entry is older than the latest due time."""
    return bool(entries) and entries[-1]["time"] < last_due(entries[0]["time"], cadence, now)
