"""The form with which a builder ends its try because the spec leaves something open (0169).

It is a file an agent wrote, so it is data: read by a strict schema, shown to the operator, never followed.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass

FILE = "SPEC-GAP.json"
MAX_BYTES, MAX_QUESTION, MAX_OPTION = 4000, 400, 200
MIN_OPTIONS, MAX_OPTIONS = 2, 4


class GapInvalid(ValueError):
    """The file is there and is not the form."""


@dataclass(frozen=True)
class Gap:
    clause: str
    question: str
    options: tuple[str, ...]

    def to_dict(self) -> dict:
        return asdict(self) | {"options": list(self.options)}


def _line(value: object, most: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > most or not value.isprintable():
        raise GapInvalid(f"a text is one printable line of at most {most} characters")
    return value.strip()


def parse(data: bytes, clauses: tuple[str, ...]) -> Gap:
    if len(data) > MAX_BYTES:
        raise GapInvalid(f"more than {MAX_BYTES} bytes")
    try:
        raw = json.loads(data)
    except (ValueError, RecursionError) as exc:
        raise GapInvalid("not JSON") from exc
    if not isinstance(raw, dict) or set(raw) != {"clause", "question", "options"}:
        raise GapInvalid("the form has exactly a clause, a question and options")
    if raw["clause"] not in clauses:
        raise GapInvalid(f"the clause is one of {', '.join(clauses)}")
    options = raw["options"]
    if not isinstance(options, list) or not MIN_OPTIONS <= len(options) <= MAX_OPTIONS:
        raise GapInvalid(f"{MIN_OPTIONS} to {MAX_OPTIONS} options")
    return Gap(raw["clause"], _line(raw["question"], MAX_QUESTION), tuple(_line(o, MAX_OPTION) for o in options))
