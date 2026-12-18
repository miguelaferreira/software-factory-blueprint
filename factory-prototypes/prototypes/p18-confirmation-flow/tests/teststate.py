"""A test factory state: a state repository of its own, seeded with test operators (0065 point 8, 0069 point 5).

This is the only way an automated test gets a confirmation: test keys, listed in a test operator list, in a state
repository whose seed no real remote pins. The hook and the verifier are the real ones.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from presence_keys import USER_PRESENT, USER_VERIFIED, TestKey

from adapters.state.interface import StatePin
from adapters.state.local_bare.adapter import LocalBareState
from p18 import apply as ap, policy, release, request as rq, verifier
from p18.active import StateStore
from p18.writer import StateWriter

RED_ZONES = Path(__file__).resolve().parents[1] / "state-seed" / "red-zones.json"
ALL_CATEGORIES = sorted({c for _p, c in json.loads(RED_ZONES.read_text())["categories"]}
                        | {policy.CATEGORY_OPERATORS, policy.CATEGORY_RED_ZONES, policy.CATEGORY_REVOCATION, policy.UNCATEGORISED})
ENROLLED = "2026-12-18"


def key_entry(key: TestKey, *, status: str = "active", user_verification: bool = True, counter: str = "monotonic",
              public_key: str = "") -> dict:
    return {"public_key": public_key or key.public_key, "provider": "test-openssl", "user_verification": user_verification,
            "counter": counter, "enrolled": ENROLLED, "enrolled_by": "seed", "status": status}


def operators_json(operators: list[dict]) -> bytes:
    return (json.dumps({"schema": policy.OPERATORS_SCHEMA, "operators": operators}, indent=2, sort_keys=True) + "\n").encode()


def operator(name: str, keys: list[dict], categories: list[str] | None = None) -> dict:
    return {"id": name, "name": f"Test operator {name}", "categories": ALL_CATEGORIES if categories is None else categories, "keys": keys}


def seed_files(tree: dict[str, bytes], operators: bytes, red_zones: bytes | None = None) -> dict[str, bytes]:
    """What an operator's hand-made first commit holds: the two lists and the release in force."""
    hashes = {name: verifier.canonical.sha256(data) for name, data in tree.items()}
    release_id = release.release_id(hashes)
    files = {f"releases/{release_id}/{name}": data for name, data in tree.items()}
    files[policy.OPERATORS_FILE] = operators
    files[policy.RED_ZONES_FILE] = red_zones or RED_ZONES.read_bytes()
    files[verifier.ACTIVE_FILE] = verifier.active_record(release_id, release.gate_set_version(hashes, tree[release.HOST_TOOLS]), "seed", "", 0)
    return files


@dataclass
class TestFactoryState:
    __test__ = False

    root: Path
    repository: LocalBareState
    writer: StateWriter
    flow: ap.Flow
    pin: StatePin
    keys: dict[str, TestKey] = field(default_factory=dict)

    @classmethod
    def seed(cls, root: Path, tree: dict[str, bytes], operators: tuple[str, ...] = ("alice",), ledger=None,
             operators_bytes: bytes | None = None, keys: dict[str, TestKey] | None = None) -> "TestFactoryState":
        root.mkdir(parents=True, exist_ok=True)
        keys = dict(keys or {})
        for name in operators:
            keys.setdefault(name, TestKey.generate(root / "test-operator-keys", name))
        listed = operators_bytes or operators_json([operator(name, [key_entry(keys[name])]) for name in operators])
        repository = LocalBareState(root / "state.git").init()
        seed = repository.seed(seed_files(tree, listed), "Seed the factory state (test operators)")
        writer = StateWriter(root / "state-writer-keys").ensure()
        pin = repository.protect(seed, writer.allowed_signers)
        flow = ap.Flow(repository, writer, StateStore(pin, root / "state-cache.json"), ledger)
        return cls(root, repository, writer, flow, pin, keys)

    # -- what an operator does, with a test key standing in for the touch ----------------------------------------------

    def sign(self, request_hash: str, operator: str, *, key: TestKey | None = None, flags: int = USER_PRESENT | USER_VERIFIED,
             counter: int | None = None, namespace: str = "factory-confirmation") -> str:
        request = ap.load(self.flow, request_hash)
        return (key or self.keys[operator]).sign(rq.message(request, operator), flags=flags, counter=counter, namespace=namespace)

    def confirm(self, request_hash: str, operator: str = "alice", **kw) -> None:
        ap.record_confirmation(self.flow, request_hash, operator, self.sign(request_hash, operator, **kw))

    def confirm_and_apply(self, request_hash: str, operators: tuple[str, ...] | None = None):
        request = ap.load(self.flow, request_hash)
        for name in operators or tuple(self.keys)[:request["core"]["required_signatures"]]:
            self.confirm(request_hash, name)
        return ap.apply(self.flow, request_hash)

    def now(self) -> int:
        return int(time.time())
