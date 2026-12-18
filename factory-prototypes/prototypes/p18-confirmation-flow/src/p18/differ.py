"""The semantic diff: every change between two trees, each with a direction (0067).

`diff` compares two views (path -> content) file by file. A file with field rules is parsed and compared field by
field; any other file is compared whole and its change is a weakening. A field with no rule, a file that does not
parse, a type that changes: weakening, with the reason `no-rule`. A request is weakening if any entry is.
"""

from __future__ import annotations

import json

from p18 import canonical, rules, sanitize, sshsig

WEAKER, STRONGER, NEUTRAL = "weaker", "stronger", "neutral"
ORDER = {WEAKER: 0, STRONGER: 1, NEUTRAL: 2}
NO_RULE = "no-rule"
EMPTY_WHEN_ABSENT = {"revokes.json": b"[]"}
ABSENT = object()


def entry(file: str, field: str, old: object, new: object, direction: str, reason: str) -> dict:
    def show(value: object) -> str:
        return "(absent)" if value is ABSENT else sanitize.one_line(json.dumps(value, sort_keys=True, ensure_ascii=False), 400)
    return {"file": sanitize.one_line(file), "field": sanitize.one_line(field), "old": show(old), "new": show(new),
            "direction": direction, "reason": reason}


def _keyed(file: str, value: object) -> object:
    """Lists whose entries have an identity are compared by it: operators by id, keys by fingerprint, network
    exceptions by test id. A list that cannot be keyed is left as it is and compared whole."""
    try:
        if file == "operators.json" and isinstance(value, dict):
            out = dict(value)
            out["operators"] = {o["id"]: o | {"keys": {sshsig.fingerprint(sshsig.public_key(k["public_key"])[1]): k for k in o["keys"]}}
                                for o in value["operators"]}
            return out
        if file == "store/network-exceptions.json" and isinstance(value, dict):
            out = dict(value)
            out["repositories"] = {name: {e["test"]: e for e in entries} for name, entries in value["repositories"].items()}
            return out
    except (KeyError, TypeError, AttributeError, sshsig.BadSignature):
        pass
    return value


def _is_set(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(v, (str, int)) and not isinstance(v, bool) for v in value)


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _members(value: object) -> list | None:
    """What a set rule compares: a list's values, or a mapping's keys."""
    if value is ABSENT:
        return []
    if isinstance(value, dict):
        return list(value)
    if isinstance(value, list) and all(isinstance(v, (str, int, list)) for v in value):
        return [json.dumps(v, sort_keys=True) if isinstance(v, list) else v for v in value]
    return None


def _field(file: str, path: tuple[str, ...], old: object, new: object, out: list[dict]) -> None:
    kind = rules.rule_for(file, path)
    name = ".".join(path)
    if kind in (rules.MORE_STRICT, rules.MORE_WEAK):
        before, after = _members(old), _members(new)
        if before is None or after is None:
            out.append(entry(file, name, old, new, WEAKER, f"{NO_RULE}: not a set"))
            return
        added, removed = [m for m in after if m not in before], [m for m in before if m not in after]
        if before != after and not added and not removed and isinstance(new, list) and file == "red-zones.json":
            out.append(entry(file, name, old, new, WEAKER, "the order of the patterns changed: the first match wins"))
        for member, sign in [(m, 1) for m in added] + [(m, -1) for m in removed]:
            stricter = (sign > 0) == (kind == rules.MORE_STRICT)
            source = new if sign > 0 else old
            shown = source[member] if isinstance(source, dict) else member  # an entry with an identity is shown whole
            out.append(entry(file, f"{name}[{sanitize.one_line(str(member), 80)}]" if name else sanitize.one_line(str(member), 80),
                             ABSENT if sign > 0 else shown, shown if sign > 0 else ABSENT,
                             STRONGER if stricter else WEAKER, f"{'added' if sign > 0 else 'removed'}; {kind}"))
        if isinstance(old, dict) and isinstance(new, dict):
            for key in sorted(set(old) & set(new)):
                if old[key] != new[key]:
                    _field(file, (*path, key), old[key], new[key], out)
        return
    if isinstance(old, dict) and isinstance(new, dict) and not kind:
        for key in sorted(set(old) | set(new)):
            if old.get(key, ABSENT) != new.get(key, ABSENT):
                _field(file, (*path, key), old.get(key, ABSENT), new.get(key, ABSENT), out)
        return
    if kind == rules.NEUTRAL:
        out.append(entry(file, name, old, new, NEUTRAL, kind))
    elif kind in (rules.LOWER, rules.HIGHER):
        comparable = (_number(old) and _number(new)) or (isinstance(old, str) and isinstance(new, str))
        if not comparable:
            out.append(entry(file, name, old, new, WEAKER, f"{NO_RULE}: added, removed or not comparable"))
        else:
            stricter = (new < old) == (kind == rules.LOWER)  # type: ignore[operator]
            out.append(entry(file, name, old, new, STRONGER if stricter else WEAKER, kind))
    elif kind == rules.STATUS:
        retiring = old == "active" and new in ("rotated", "lost", "compromised")
        out.append(entry(file, name, old, new, STRONGER if retiring else WEAKER,
                         "a key retired" if retiring else "a key's status changed other than by retiring it"))
    elif kind == rules.FIXED:
        out.append(entry(file, name, old, new, WEAKER, kind))
    else:
        out.append(entry(file, name, old, new, WEAKER, NO_RULE))


def diff_file(file: str, old: bytes | None, new: bytes | None) -> list[dict]:
    """The entries for one file whose bytes differ. `None` is a file that is not there."""
    def blob(data: bytes | None) -> object:
        return ABSENT if data is None else f"sha256:{canonical.sha256(data)[:16]} ({len(data)} bytes)"
    if file not in rules.FILES:
        change = "a new file" if old is None else "a file removed" if new is None else "content changed"
        return [entry(file, "", blob(old), blob(new), WEAKER, f"{NO_RULE}: {change}; every byte of code, configuration and locks counts")]
    if file in EMPTY_WHEN_ABSENT:  # a list that is simply empty when the file is not there
        old, new = old if old is not None else EMPTY_WHEN_ABSENT[file], new if new is not None else EMPTY_WHEN_ABSENT[file]
    if old is None or new is None:
        return [entry(file, "", blob(old), blob(new), WEAKER, f"{NO_RULE}: a policy file {'added' if old is None else 'removed'}")]
    try:
        before, after = json.loads(old), json.loads(new)
    except (ValueError, UnicodeDecodeError):
        return [entry(file, "", blob(old), blob(new), WEAKER, f"{NO_RULE}: the file does not parse")]
    out: list[dict] = []
    _field(file, (), _keyed(file, before), _keyed(file, after), out)
    return out or [entry(file, "", blob(old), blob(new), NEUTRAL, "formatting only: the parsed values are equal")]


def diff(old, new, prefix: str = "") -> list[dict]:
    """Every entry between two views, weakenings first. `old` and `new` have `hashes()` and `read(path)`."""
    before, after = old.hashes(), new.hashes()
    out: list[dict] = []
    for path in sorted(set(before) | set(after)):
        if before.get(path) != after.get(path):
            out += diff_file(prefix + path, old.read(path) if path in before else None, new.read(path) if path in after else None)
    return sorted(out, key=lambda e: (ORDER[e["direction"]], e["file"], e["field"]))


def weakening(entries: list[dict]) -> list[dict]:
    return [e for e in entries if e["direction"] == WEAKER]


def two_person_lost(old_eligible: int, new_eligible: int) -> dict | None:
    """0071 point 4: a list change after which fewer than two operators can confirm list changes."""
    if old_eligible >= 2 > new_eligible:
        return {"file": "operators.json", "field": "", "old": f"{old_eligible} eligible operators", "new": f"{new_eligible}",
                "direction": WEAKER, "reason": "after this change the two-person rule no longer applies"}
    return None


def leaves(value: object, path: tuple[str, ...] = ()):
    """Every leaf field of a parsed file, for M5: a scalar, or a list (a list is one field)."""
    if isinstance(value, dict) and value:
        for key in sorted(value):
            yield from leaves(value[key], (*path, key))
    else:
        yield path


def coverage(file: str, data: bytes) -> dict:
    """M5: how many of a file's fields have a rule, and which fall to `no-rule`."""
    if file not in rules.FILES:
        return {"fields": 1, "with_rule": 0, "no_rule": [""], "whole_file": True}
    value = _keyed(file, json.loads(data))
    without = []
    total = 0
    for path in leaves(value):
        total += 1
        # a leaf is covered by its own rule or by a set rule on a parent (its entries are then the unit)
        if not any(rules.rule_for(file, path[:n]) for n in range(len(path), -1, -1)):
            without.append(".".join(path))
    return {"fields": total, "with_rule": total - len(without), "no_rule": without, "whole_file": False}
