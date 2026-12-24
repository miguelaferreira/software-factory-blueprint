"""The candidate, its hash, and the shape of a gate result and of a rejection."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field, fields

HASH_DOMAIN = b"factory-candidate-v1\n"
PASS, FAIL, MISSING = "pass", "fail", "missing"
INTEGRITY_VERIFIED, INTEGRITY_UNVERIFIED, INTEGRITY_TAMPERED = "verified", "unverified", "tampered"  # 0051
SCOPE_ALWAYS = frozenset({"task", "task_type", "repository", "allowed", "tests_from"})
NO_ENVIRONMENT = "none"  # the fifth key when no environment could be resolved (0045)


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
    """What a result is a result for (0027, 0033, 0045): the candidate's bytes, the commit it applies to, the gate set
    that judged it, the scope it was judged under and the dependency environment it ran in. Five, on every result:
    G0's verdict depends on the scope and the task type, G2 on the repository the scope names, and G0 to G3 on the
    installed dependencies, so no result is portable across scopes or environments."""

    patch_hash: str
    base: str
    gate_set: str
    scope: str
    environment: str = NO_ENVIRONMENT


@dataclass(frozen=True)
class Candidate:
    """What a cell proposed: bytes read once, then never re-read from where the cell wrote them."""

    patch: bytes
    message: bytes
    base: str

    def keys(self, gate_set: str, scope: "Scope", environment: str = NO_ENVIRONMENT) -> Keys:
        return Keys(patch_hash(self.patch, self.message), self.base, gate_set, scope.sha256(), environment)


@dataclass(frozen=True)
class Scope:
    """Stands in for what the scheduler issues with a task."""

    task: str
    task_type: str
    repository: str
    allowed: tuple[str, ...]
    tests_from: str = ""  # the test-writer task whose red tests this task must turn green (0049); "" for none
    # 0165: what the task was issued under. In the hash, so a result earned under one spec, budget or model is no result
    # under another. Left out of the hash while empty, so a scope issued without them hashes as it did before.
    spec: str = ""
    plan: str = ""
    clauses: tuple[str, ...] = ()
    risk: str = ""
    budget_usd: float = 0.0
    model: str = ""

    @classmethod
    def from_json(cls, data: dict) -> "Scope":
        if unknown := set(data) - {f.name for f in fields(cls)}:
            raise ValueError(f"a scope has no field {sorted(unknown)}: nothing would bind a result to it")
        return cls(**{k: tuple(v) if isinstance(v, list) else v for k, v in data.items()})

    def sha256(self) -> str:
        body = {k: v for k, v in asdict(self).items() if v or k in SCOPE_ALWAYS}
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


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
