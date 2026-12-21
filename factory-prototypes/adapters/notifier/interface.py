"""Notifier contract (capability: telling an operator that something waits; 0113).

A notice is four fixed fields and the operator it is for. An adapter delivers it and does nothing else: it registers
no action, no link and no reply, and it never receives a request's text.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Notice:
    operator: str
    subject: str  # the request's hash, or the hash of what a notice is about
    kind: str  # from the fixed list of request and notice kinds
    code: str  # the short code P18 derives from the subject
    command: str  # what the operator types

    def text(self) -> str:
        return f"Factory: {self.kind} {self.code} waits. Run: {self.command}"


class Notifier(Protocol):
    name: str
    requirements: tuple[str, ...]

    def send(self, notice: Notice) -> bool:
        """Deliver the notice. True if the channel took it."""
        ...
