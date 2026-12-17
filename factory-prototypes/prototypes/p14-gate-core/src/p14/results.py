"""The candidate, its hash, and the shape of a gate result and of a rejection."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field

HASH_DOMAIN = b"factory-candidate-v1\n"
PASS, FAIL, MISSING = "pass", "fail", "missing"
INTEGRITY_UNVERIFIED = "unverified (P15)"


def _frame(label: str, data: bytes) -> bytes:
    return label.encode() + b" " + str(len(data)).encode() + b"\n" + data + b"\n"


def patch_hash(patch: bytes, message: bytes) -> str:
    """The first key of a gate result (0027).

    SHA-256 over the exact bytes of the patch and of the commit text, each behind its label and
    byte length. Nothing is canonicalised: not line endings, whitespace, header order, modes or
    the order of files. A patch that differs by one byte is a different candidate, and one
    that means the same but is spelled differently is gated again. The commit text is inside
    the hash because it ends up in the merged history. The length framing makes the
    concatenation unambiguous, so no move of bytes between patch and text keeps the hash."""
    return hashlib.sha256(HASH_DOMAIN + _frame("patch", patch) + _frame("message", message)).hexdigest()


@dataclass(frozen=True)
class Keys:
    """What a result is a result for (0027, 0033): the candidate's bytes, the commit it applies to, the gate set that
    judged it and the scope it was judged under. Four, on every result: G0's verdict depends on the scope and the
    task type, and G2 on the repository the scope names, so no result is portable across scopes."""

    patch_hash: str
    base: str
    gate_set: str
    scope: str


@dataclass(frozen=True)
class Candidate:
    """What a cell proposed: bytes read once, then never re-read from where the cell wrote them."""

    patch: bytes
    message: bytes
    base: str

    def keys(self, gate_set: str, scope: "Scope") -> Keys:
        return Keys(patch_hash(self.patch, self.message), self.base, gate_set, scope.sha256())


@dataclass(frozen=True)
class Scope:
    """Stands in for what the scheduler issues with a task."""

    task: str
    task_type: str
    repository: str
    allowed: tuple[str, ...]

    @classmethod
    def from_json(cls, data: dict) -> "Scope":
        return cls(task=data["task"], task_type=data["task_type"], repository=data["repository"],
                   allowed=tuple(data["allowed"]))

    def sha256(self) -> str:
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class Finding:
    """One line of the structured rejection report: gate, location and message (gates doc)."""

    gate: str
    code: str
    location: str
    message: str


@dataclass
class GateResult:
    gate: str
    result: str
    keys: Keys
    findings: list[Finding] = field(default_factory=list)
    details: dict = field(default_factory=dict)
    duration_s: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "GateResult":
        return cls(gate=data["gate"], result=data["result"], keys=Keys(**data["keys"]),
                   findings=[Finding(**f) for f in data["findings"]], details=data["details"],
                   duration_s=data["duration_s"])
