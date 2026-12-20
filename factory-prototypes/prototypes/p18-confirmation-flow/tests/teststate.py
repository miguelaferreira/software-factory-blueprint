"""A test factory state: a state repository of its own, seeded with test operators (0090 point 8, 0094 point 5).

This is the only way an automated test gets a confirmation: test keys, listed in a test operator list, in a state
repository whose seed no real remote pins. The hook and the verifier are the real ones.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from presence_keys import USER_PRESENT, USER_VERIFIED, TestKey

from adapters.state.interface import StatePin
from adapters.state.local_bare.adapter import LocalBareState
from p14.gitutil import scratch
from p18 import apply as ap, policy, request as rq, seed
from p18.active import StateStore
from p18.state import REF
from p18.writer import StateWriter, build_commit

RED_ZONES = Path(__file__).resolve().parents[1] / "state-seed" / "red-zones.json"
ALL_CATEGORIES = sorted({c for _p, c in json.loads(RED_ZONES.read_text())["categories"]}
                        | {policy.CATEGORY_OPERATORS, policy.CATEGORY_RED_ZONES, policy.CATEGORY_REVOCATION, policy.UNCATEGORISED})
ENROLLED = "2026-12-18"
ALICE, BOB = "alice", "bob"
WRITER = "the-state-writer"  # `raw_push(key=WRITER)`: sign as the state writer, as a process with the operator's rights could
REFUSAL = re.compile(r"factory (?:state|remote) refused: ([a-z0-9-]+)")
GIT_REFUSED = "refused-by-git"
STAND_IN_RUNTIME = "recorded-stand-in"
STAND_IN_NOTE = "the replay evidence in this test is a stand-in the test recorded, not a run of the corpus"


def refusal_code(message: str) -> str:
    """The code a hook gave for refusing a push, from what the pusher saw."""
    found = REFUSAL.search(message)
    return found.group(1) if found else GIT_REFUSED


def stand_in_replay(core: dict) -> dict:
    """Evidence with the shape of a replay, for tests that are about something else. The verifier checks that a
    weakening request carries a replay for its candidate; whether the replay is true is Z1's word (0094, gap G3)."""
    return {"replay": {STAND_IN_RUNTIME: {"release": core["change"], "gate_set": core["gate_set"], "cases": [], "not_replayed": [], "passed": 0, "errors": 0,
                                         "wall_ms": 0, "cached": True, "capped": False}}, "suite": {}, "consequences": [STAND_IN_NOTE]}


def with_json(tree: dict[str, bytes], path: str, change) -> dict[str, bytes]:
    """A copy of a release tree with one JSON file changed by `change(value)`."""
    value = json.loads(tree[path])
    change(value)
    return tree | {path: (json.dumps(value, indent=2) + "\n").encode()}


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
    return seed.seed_files(tree, operators, red_zones or RED_ZONES.read_bytes())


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

    def tree(self) -> dict[str, bytes]:
        view = self.flow.state().release_view()
        return {name: view.read(name) for name in view.entries}

    def raw_push(self, files: dict[str, bytes], *, key=WRITER, remove: tuple[str, ...] = (), when: int | None = None,
                 parent: str = "", parents: list[str] | None = None, ref: str = REF, force: bool = False) -> tuple[bool, str]:
        """Push a commit past Z1's own code, straight at the state repository's hook, the way a process with the
        operator's user rights (and so the state writer's key) could. (accepted, the hook's refusal code)."""
        with scratch(Path(self.repository.url)) as sc:
            commit = build_commit(sc, parent or self.repository.tip(), files, "written past Z1",
                                  self.writer.private if key is WRITER else key, remove=remove, when=when, parents=parents)
            proc = sc.git(["push", *(["--force"] if force else []), self.repository.url, f"{commit}:{ref}"], check=False)
        return proc.returncode == 0, "" if proc.returncode == 0 else refusal_code(proc.stderr.decode(errors="replace"))
