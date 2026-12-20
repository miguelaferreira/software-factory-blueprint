"""The semantic diff: every change between two trees, each with a direction (0092).

`diff` compares two views (path -> content) file by file. A file with field rules is parsed and compared field by
field; any other file is compared whole and its change is a weakening. A field with no rule, a file that does not
parse, a type that changes: weakening, with the reason `no-rule`. A request is weakening if any entry is.
"""

from __future__ import annotations

import datetime
import difflib
import json
import re

from p18 import canonical, rules, sanitize, sshsig

WEAKER, STRONGER, NEUTRAL = "weaker", "stronger", "neutral"
ORDER = {WEAKER: 0, STRONGER: 1, NEUTRAL: 2}
NO_RULE = "no rule covers this"
EMPTY_WHEN_ABSENT = {"revokes.json": b"[]"}
ABSENT = object()
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")  # 0105 point 1: the one form a date has, here and in G2
PATCH_LINES, PATCH_WIDTH = 200, 80  # 0105 point 8: how much of a changed file a request shows
TWO_PERSON_ENDS = "after this change the two-person rule no longer applies"
TWO_PERSON_LOST = "after this change a request in this category cannot get two signatures"
PATH_MOVES = "this path moves to another category"
WHOLE_FILE = "every byte of code, configuration and locks counts"  # a file with no field rules is compared whole


def entry(file: str, field: str, old: object, new: object, direction: str, what: str, patch: dict | None = None) -> dict:
    """One change. `reason` says what the change does, then which way it points (0105 point 8): "removed (stronger)"."""
    def show(value: object) -> str:
        return "(absent)" if value is ABSENT else sanitize.one_line(json.dumps(value, sort_keys=True, ensure_ascii=False), 400)
    found = {"file": sanitize.one_line(file), "field": sanitize.one_line(field), "old": show(old), "new": show(new),
             "direction": direction, "reason": f"{what} ({direction})"}
    return found | ({"patch": patch} if patch else {})


def day(value: object) -> datetime.date | None:
    """The date a `YYYY-MM-DD` string names; None for anything else, a date that does not exist included."""
    if not (isinstance(value, str) and DATE.fullmatch(value)):
        return None
    try:
        return datetime.date(int(value[:4]), int(value[5:7]), int(value[8:]))
    except ValueError:
        return None


def patch(old: bytes | None, new: bytes | None) -> dict | None:
    """A unified diff of a text file compared whole, every line cleaned and cut to fit; None for a file that is not
    text. A request carries it, so it is part of what the operator signs."""
    try:
        before, after = ((data or b"").decode("utf-8") for data in (old, new))
    except UnicodeDecodeError:
        return None
    if "\0" in before or "\0" in after:
        return None
    lines = list(difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=2))[2:]
    if not lines:  # the bytes differ and no line does
        lines = ["(no line differs: only line endings or the end of the file)"]
    shown = [sanitize.one_line(line, PATCH_WIDTH) for line in lines[:PATCH_LINES]]
    return {"lines": shown, "cut": max(0, len(lines) - PATCH_LINES)}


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
            out.append(entry(file, name, old, new, WEAKER, f"changed; {NO_RULE}: not a set"))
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
                             STRONGER if stricter else WEAKER, "added" if sign > 0 else "removed"))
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
        out.append(entry(file, name, old, new, NEUTRAL, "changed; no gate reads it"))
    elif kind in (rules.LOWER, rules.HIGHER):
        if not (_number(old) and _number(new)):
            out.append(entry(file, name, old, new, WEAKER, f"added, removed or not a number; {NO_RULE}"))
        else:
            stricter = (new < old) == (kind == rules.LOWER)  # type: ignore[operator]
            out.append(entry(file, name, old, new, STRONGER if stricter else WEAKER, "lowered" if new < old else "raised"))  # type: ignore[operator]
    elif kind == rules.EARLIER:
        before, after = day(old), day(new)
        if before is None or after is None:  # any other form, old or new, is not something G2 reads (0105 point 1)
            out.append(entry(file, name, old, new, WEAKER, "not a date in the form YYYY-MM-DD on both sides"))
        else:
            out.append(entry(file, name, old, new, STRONGER if after < before else WEAKER, "made earlier" if after < before else "made later"))
    elif kind == rules.STATUS:
        retiring = old == "active" and new in ("rotated", "lost", "compromised")
        out.append(entry(file, name, old, new, STRONGER if retiring else WEAKER,
                         "a key retired" if retiring else "a key's status changed other than by retiring it"))
    elif kind == rules.FIXED:
        out.append(entry(file, name, old, new, WEAKER, "changed; any change here counts"))
    else:
        out.append(entry(file, name, old, new, WEAKER, f"changed; {NO_RULE}"))


def diff_file(file: str, old: bytes | None, new: bytes | None, patches: bool = True) -> list[dict]:
    """The entries for one file whose bytes differ. `None` is a file that is not there. A file with no field rules is
    compared whole, and its entry carries a diff of its text when `patches`."""
    def blob(data: bytes | None) -> object:
        return ABSENT if data is None else f"sha256:{canonical.sha256(data)[:16]} ({len(data)} bytes)"
    if file not in rules.FILES:
        change = "a new file" if old is None else "a file removed" if new is None else "content changed"
        return [entry(file, "", blob(old), blob(new), WEAKER, f"{change}; {WHOLE_FILE}",
                      patch(old, new) if patches else None)]
    if file in EMPTY_WHEN_ABSENT:  # a list that is simply empty when the file is not there
        old, new = old if old is not None else EMPTY_WHEN_ABSENT[file], new if new is not None else EMPTY_WHEN_ABSENT[file]
    if old is None or new is None:
        return [entry(file, "", blob(old), blob(new), WEAKER, f"a policy file {'added' if old is None else 'removed'}")]
    try:
        before, after = json.loads(old), json.loads(new)
    except (ValueError, UnicodeDecodeError):
        return [entry(file, "", blob(old), blob(new), WEAKER, "the file does not parse")]
    out: list[dict] = []
    _field(file, (), _keyed(file, before), _keyed(file, after), out)
    return out or [entry(file, "", blob(old), blob(new), NEUTRAL, "formatting only: the parsed values are equal")]


def diff(old, new, prefix: str = "", patches: bool = True) -> list[dict]:
    """Every entry between two views, weakenings first. `old` and `new` have `hashes()` and `read(path)`."""
    before, after = old.hashes(), new.hashes()
    out: list[dict] = []
    for path in sorted(set(before) | set(after)):
        if before.get(path) != after.get(path):
            out += diff_file(prefix + path, old.read(path) if path in before else None, new.read(path) if path in after else None, patches)
    return sorted(out, key=lambda e: (ORDER[e["direction"]], e["file"], e["field"]))


def weakening(entries: list[dict]) -> list[dict]:
    return [e for e in entries if e["direction"] == WEAKER]


def two_person_losses(old_operators, new_operators, old_zones, new_zones) -> list[dict]:
    """0101 point 1: what a list change takes from the two-person rule. One entry when fewer than two operators stay
    listed at all; otherwise one for every category that two operators could confirm before and fewer than two can
    after. Every one is a weakening that names what is lost."""
    before, after = len(old_operators.listed()), len(new_operators.listed())
    if before >= 2 > after:
        return [entry("operators.json", "two-person rule", f"{before} operators listed", f"{after}", WEAKER, TWO_PERSON_ENDS)]
    out = []
    for category in sorted(set(old_zones.all_categories()) | set(new_zones.all_categories())):
        had, has = len(old_operators.eligible([category])), len(new_operators.eligible([category]))
        if had >= 2 > has:
            out.append(entry("operators.json", f"two-person rule[{category}]", f"{had} eligible operators", f"{has}", WEAKER, TWO_PERSON_LOST))
    return out


def moved_paths(old_zones, new_zones, paths) -> list[dict]:
    """0101 point 2: every path of the active release whose category changes with the Red Zone list's patterns. A set
    comparison of the patterns cannot say what a first-match list does; this can, for the paths that exist."""
    out = []
    for path in sorted(paths):
        was, now = old_zones.category(path), new_zones.category(path)
        if was != now:
            out.append(entry("red-zones.json", f"category of {path}", was, now, WEAKER, PATH_MOVES))
    return out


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
