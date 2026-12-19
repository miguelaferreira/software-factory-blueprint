"""The operator list and the Red Zone list: their shape, categories by path, and how many signatures a request needs
(0065 point 4, 0071). Pure; a list that does not have exactly this shape is no list at all."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from p18 import canonical, sshsig

OPERATORS_FILE, RED_ZONES_FILE = "operators.json", "red-zones.json"
OPERATORS_SCHEMA, RED_ZONES_SCHEMA = "factory.operators/1", "factory.red-zones/1"
CATEGORY_OPERATORS, CATEGORY_RED_ZONES, CATEGORY_REVOCATION = "operator-list", "red-zone-list", "release-revocation"
UNCATEGORISED, WEAKENING = "uncategorised", "weakening"
STATUS_ACTIVE, STATUS_COMPROMISED = "active", "compromised"
STATUSES = (STATUS_ACTIVE, "rotated", "lost", STATUS_COMPROMISED)
COUNTERS = ("none", "monotonic")
COUNTER_NONE, COUNTER_MONOTONIC = COUNTERS
ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
RULE_NOT_APPLIED = "two-person rule not applied"  # the sentence a request shows when one operator is listed (0071 point 3)
STATE_WRITERS = "state_writers"  # 0079 point 4: the keys of an operator's own Z1, optional in an operator's entry
WRITER_KEY = re.compile(r"ssh-ed25519 [A-Za-z0-9+/]{60,80}={0,2}")
OPERATOR_FIELDS = frozenset({"id", "name", "categories", "keys"})


class BadList(ValueError):
    pass


class TwoPersonNotSatisfiable(ValueError):
    """0076 point 3: two operators are listed, the request needs two signatures, and fewer than two can give one."""


@dataclass(frozen=True)
class Key:
    public_key: str
    key_type: str
    fingerprint: str
    provider: str
    user_verification: bool
    counter: str
    status: str


@dataclass(frozen=True)
class Operator:
    id: str
    name: str
    categories: tuple[str, ...]
    keys: tuple[Key, ...]
    state_writers: tuple[str, ...] = ()

    def active_keys(self) -> tuple[Key, ...]:
        return tuple(k for k in self.keys if k.status == STATUS_ACTIVE)


def _need(condition: bool, message: str) -> None:
    if not condition:
        raise BadList(message)


def _json(data: bytes, schema: str) -> dict:
    try:
        value = json.loads(data.decode("utf-8"), object_pairs_hook=canonical._no_duplicates)
    except (UnicodeDecodeError, ValueError) as exc:
        raise BadList(f"does not parse: {exc}") from exc
    _need(isinstance(value, dict) and value.get("schema") == schema, f"not a {schema} file")
    return value


@dataclass(frozen=True)
class Operators:
    operators: tuple[Operator, ...]

    @classmethod
    def parse(cls, data: bytes) -> "Operators":
        value = _json(data, OPERATORS_SCHEMA)
        _need(set(value) == {"schema", "operators"} and isinstance(value["operators"], list), "unknown top-level fields")
        found, seen_keys = [], set()
        for entry in value["operators"]:
            _need(isinstance(entry, dict) and OPERATOR_FIELDS <= set(entry) <= OPERATOR_FIELDS | {STATE_WRITERS}, "an operator's fields")
            writers = entry.get(STATE_WRITERS, [])
            _need(isinstance(writers, list) and all(isinstance(w, str) and WRITER_KEY.fullmatch(w) for w in writers)
                  and len(set(writers)) == len(writers), f"{entry.get('id')!r}: state writer keys are `ssh-ed25519 <key>`, each once")
            _need(isinstance(entry["id"], str) and ID.fullmatch(entry["id"]) is not None, f"operator id {entry.get('id')!r}")
            _need(isinstance(entry["name"], str) and isinstance(entry["categories"], list) and isinstance(entry["keys"], list)
                  and all(isinstance(c, str) for c in entry["categories"]), f"{entry['id']}: field types")
            keys = []
            for raw in entry["keys"]:
                _need(isinstance(raw, dict) and set(raw) == {"public_key", "provider", "user_verification", "counter",
                                                              "enrolled", "enrolled_by", "status"}, f"{entry['id']}: a key's fields")
                _need(isinstance(raw["user_verification"], bool) and raw["counter"] in COUNTERS and raw["status"] in STATUSES
                      and all(isinstance(raw[k], str) for k in ("public_key", "provider", "enrolled", "enrolled_by"))
                      and DATE.fullmatch(raw["enrolled"]) is not None, f"{entry['id']}: a key's values")
                try:
                    key_type, blob = sshsig.public_key(raw["public_key"])
                except sshsig.BadSignature as exc:
                    raise BadList(f"{entry['id']}: {exc}") from exc
                # 0065 point 1: a key without presence is never listed as active, whoever asks and whatever it is for.
                _need(key_type in sshsig.PRESENCE_KEY_TYPES, f"{entry['id']}: key-type-without-presence: {key_type}")
                fingerprint = sshsig.fingerprint(blob)
                _need(fingerprint not in seen_keys, f"{entry['id']}: the key {fingerprint} is listed twice")
                seen_keys.add(fingerprint)
                keys.append(Key(raw["public_key"], key_type, fingerprint, raw["provider"], raw["user_verification"],
                                raw["counter"], raw["status"]))
            found.append(Operator(entry["id"], entry["name"], tuple(entry["categories"]), tuple(keys), tuple(writers)))
        _need(len({o.id for o in found}) == len(found), "an operator id is listed twice")
        return cls(tuple(found))

    def get(self, operator: str) -> Operator | None:
        return next((o for o in self.operators if o.id == operator), None)

    def eligible(self, categories: list[str]) -> list[Operator]:
        """Operators with an active key who hold every category named."""
        return [o for o in self.operators if o.active_keys() and set(categories) <= set(o.categories)]

    def listed(self) -> list[Operator]:
        """Operators who can sign at all: the ones with an active key (0076 point 3)."""
        return [o for o in self.operators if o.active_keys()]

    def writers(self) -> list[str]:
        """Every state-writer key an operator's entry names (0079 point 4)."""
        return [w for o in self.operators for w in o.state_writers]

    def compromised(self) -> set[str]:
        return {k.fingerprint for o in self.operators for k in o.keys if k.status == STATUS_COMPROMISED}


@dataclass(frozen=True)
class RedZones:
    categories: tuple[tuple[str, str], ...]  # (path pattern, category), first match wins
    two_person: tuple[str, ...]
    expiry_days: int
    cumulative_window_days: int
    rationale_max_chars: int
    rubber_stamp: dict
    volume: dict

    @classmethod
    def parse(cls, data: bytes) -> "RedZones":
        value = _json(data, RED_ZONES_SCHEMA)
        fields = {"schema", "categories", "two_person", "expiry_days", "cumulative_window_days", "rationale_max_chars",
                  "rubber_stamp", "volume"}
        _need(set(value) == fields, f"fields {sorted(set(value) ^ fields)}")
        _need(isinstance(value["categories"], list) and all(isinstance(p, list) and len(p) == 2 and all(isinstance(x, str) for x in p)
                                                            for p in value["categories"]), "categories")
        _need(isinstance(value["two_person"], list) and all(isinstance(c, str) for c in value["two_person"]), "two_person")
        for name in ("expiry_days", "cumulative_window_days", "rationale_max_chars"):
            _need(isinstance(value[name], int) and not isinstance(value[name], bool) and value[name] > 0, name)
        _need(isinstance(value["rubber_stamp"], dict) and set(value["rubber_stamp"]) == {"window", "fast", "fast_s", "weakening_min_s"}
              and all(isinstance(v, int) for v in value["rubber_stamp"].values()), "rubber_stamp")
        _need(isinstance(value["volume"], dict) and set(value["volume"]) == {"requests", "days"}
              and all(isinstance(v, int) for v in value["volume"].values()), "volume")
        return cls(tuple((p, c) for p, c in value["categories"]), tuple(value["two_person"]), value["expiry_days"],
                   value["cumulative_window_days"], value["rationale_max_chars"], dict(value["rubber_stamp"]), dict(value["volume"]))

    def category(self, path: str) -> str:
        for pattern, category in self.categories:
            if pattern == path or (pattern.endswith("/**") and path.startswith(pattern[:-2])):
                return category
        return UNCATEGORISED

    def categories_for(self, paths: list[str]) -> list[str]:
        return sorted({self.category(p) for p in paths})

    def required(self, operators: Operators, categories: list[str], weakening: bool) -> tuple[int, str]:
        """How many operators must sign, and the sentence the request shows for it (0071 point 3, 0076 point 3).
        TwoPersonNotSatisfiable when two operators are listed and fewer than two hold what the request touches."""
        eligible, listed = len(operators.eligible(categories)), len(operators.listed())
        why = sorted(set(categories) & set(self.two_person)) + ([WEAKENING] if weakening and WEAKENING in self.two_person else [])
        if not why:
            return 1, "one signature: no two-person category is touched and nothing is weakened"
        if listed < 2:
            return 1, f"{RULE_NOT_APPLIED} ({', '.join(why)}): {listed} operator on the list"
        if eligible >= 2:
            return 2, f"two signatures from two operators: {', '.join(why)}"
        raise TwoPersonNotSatisfiable(f"{', '.join(why)}: {eligible} of the {listed} listed operators hold {', '.join(sorted(categories))}")

    def all_categories(self) -> list[str]:
        """Every category a request can fall in under this list."""
        return sorted({c for _p, c in self.categories} | {UNCATEGORISED, CATEGORY_OPERATORS, CATEGORY_RED_ZONES, CATEGORY_REVOCATION})


def control_digest(active_release: str, operators: bytes, red_zones: bytes, revocations: list[str]) -> str:
    """`base` of every request (0064 point 6): what any apply or rollback changes."""
    return canonical.digest({"active": active_release, "operators": canonical.sha256(operators),
                             "red_zones": canonical.sha256(red_zones), "revocations": sorted(revocations)})
