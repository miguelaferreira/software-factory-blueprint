"""Requests: the core Z1 computes from the change and the base, the message an operator signs, and the rendering
(0091). Pure: the same functions build a request before it is committed and recompute it in a verifier."""

from __future__ import annotations

import calendar
import hashlib
import json
import time
from dataclasses import dataclass, field

from p18 import canonical, codes, differ, policy, release, sanitize

SCHEMA = "factory.request/1"
KIND_STORE, KIND_RELEASE, KIND_OPERATORS, KIND_RED_ZONES, KIND_REVOCATION = "gate-store", "release", "operator-list", "red-zone-list", "revocation"
LIST_KINDS = {KIND_OPERATORS: policy.OPERATORS_FILE, KIND_RED_ZONES: policy.RED_ZONES_FILE}
REVOCATION_FILE, REVOCATION_SCHEMA = "revocation.json", "factory.revocation/1"
CHANGE_FILES = (policy.OPERATORS_FILE, policy.RED_ZONES_FILE, REVOCATION_FILE)
MODE_NORMAL, MODE_EMERGENCY = "normal", "emergency"
MESSAGE_HEADER = "factory-confirmation/1"
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
DAY_S = 86400
EMERGENCY_BANNER = "EMERGENCY: the corpus was not replayed"
EMERGENCY_RULE = "emergency: the replay is skipped, the signatures are not"
WEAKENS = "THIS CHANGE WEAKENS THE FACTORY"
GETS_THROUGH = "What would now get through:"
NO_CASE = "No corpus case covers this weakening."
WHAT_CHANGES = "What it changes:"
WEAKENINGS = "Weakenings:"
TESTS_SHOWN = 12  # how many test names a group of replay cases lists before it says how many more
RATIONALE_MARK = "---- proposer's rationale: UNTRUSTED text, written by whoever proposed the change ----"


class RequestError(ValueError):
    """Why a request cannot be built or does not hold. `code` is stable."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(f"{code}: {message}" if message else code)
        self.code, self.message = code, message


def stamp(seconds: int) -> str:
    return time.strftime(TIME_FORMAT, time.gmtime(seconds))


def seconds(text: object) -> int:
    try:
        return calendar.timegm(time.strptime(str(text), TIME_FORMAT))
    except ValueError as exc:
        raise RequestError(codes.REQUEST_MALFORMED, f"not a time: {text!r}") from exc


def change_hash(name: str, data: bytes) -> str:
    return hashlib.sha256(b"factory-change-v1\0" + name.encode() + b"\0" + data).hexdigest()


@dataclass
class Control:
    """What is in force at one commit of the state (0089 point 6)."""

    operators_bytes: bytes
    red_zones_bytes: bytes
    active: dict
    revocations: frozenset[str]

    @property
    def operators(self) -> policy.Operators:
        return policy.Operators.parse(self.operators_bytes)

    @property
    def red_zones(self) -> policy.RedZones:
        return policy.RedZones.parse(self.red_zones_bytes)

    @property
    def release(self) -> str:
        return self.active["release"]

    @property
    def base(self) -> str:
        return policy.control_digest(self.release, self.operators_bytes, self.red_zones_bytes, sorted(self.revocations))


@dataclass
class History:
    """What the walk from the seed has seen so far: which releases were active and by whose keys, which requests are
    spent, the last counter of every key, and the times the health signals read."""

    activations: list[dict] = field(default_factory=list)  # {release, gate_set, by, time, keys}
    applied: dict[str, dict] = field(default_factory=dict)  # request -> {kind, mode, time, operators}
    rejected: set[str] = field(default_factory=set)
    counters: dict[str, int] = field(default_factory=dict)  # key fingerprint -> last accepted counter
    requests: dict[str, dict] = field(default_factory=dict)  # request -> {time, kind, weakening, mode}
    confirmations: list[dict] = field(default_factory=list)  # {request, operator, key, counter, time}
    rollbacks: int = 0
    posthoc: set[str] = field(default_factory=set)

    def keys_behind(self, release_id: str) -> list[set[str]]:
        """For every time the release became active by a request: the keys whose confirmations applied it. A release
        that came with the seed has an empty set (the operator vouched for it by hand)."""
        return [set(a["keys"]) for a in self.activations if a["release"] == release_id and not a["by"].startswith("rollback:")]

    def left_by_rollback(self) -> set[str]:
        """The releases a rollback moved away from (0102 point 2)."""
        return {self.activations[i - 1]["release"] for i, a in enumerate(self.activations) if i and a["by"].startswith("rollback:")}

    def active_at(self, when: int) -> str:
        """The release that was active at `when`; the first one ever if `when` is before the seed."""
        current = self.activations[0]["release"] if self.activations else ""
        for activation in self.activations:
            if activation["time"] <= when:
                current = activation["release"]
        return current


# -- the core ---------------------------------------------------------------------------------------------------------

def _signatures(control: Control, categories: list[str], weakening: bool, mode: str, kind: str) -> tuple[int, str]:
    """0096 point 3 and 0101 point 3. An emergency skips the replay and nothing else (0104 point 1)."""
    if mode == MODE_EMERGENCY and kind in LIST_KINDS:
        raise RequestError(codes.EMERGENCY_NOT_FOR_THE_LISTS, "the operator list and the Red Zone list have no bypass (0096)")
    try:
        required, rule = control.red_zones.required(control.operators, categories, weakening)
    except policy.TwoPersonNotSatisfiable as exc:
        raise RequestError(codes.TWO_PERSON_NOT_SATISFIABLE, str(exc)) from exc
    return required, f"{EMERGENCY_RULE}; {rule}" if mode == MODE_EMERGENCY else rule


def release_core(control: Control, history: History, candidate, releases, created: int, mode: str) -> dict:
    """The core of a gate-store or release request. `candidate` and `releases(id)` are views of release trees."""
    hashes = candidate.hashes()
    bad = release.well_formed(sorted(hashes))
    if bad:
        raise RequestError(codes.RELEASE_TREE_MALFORMED, bad)
    change = release.release_id(hashes)
    base_view = releases(control.release)
    base_hashes = base_view.hashes()
    differing = sorted(p for p in set(hashes) | set(base_hashes) if hashes.get(p) != base_hashes.get(p))
    if not differing:
        raise RequestError(codes.NO_CHANGE, "the candidate is the active release")
    entries = differ.diff(base_view, candidate)
    kind = KIND_STORE if all(p.startswith(release.STORE) for p in differing) else KIND_RELEASE
    revokes = []
    if release.REVOKES in differing:
        try:
            now = json.loads(candidate.read(release.REVOKES)) if release.REVOKES in hashes else []
            before = json.loads(base_view.read(release.REVOKES)) if release.REVOKES in base_hashes else []
            revokes = sorted(set(now) - set(before))
        except (ValueError, TypeError) as exc:
            raise RequestError(codes.RELEASE_TREE_MALFORMED, f"{release.REVOKES}: {exc}") from exc
        if not all(isinstance(r, str) and r in {a["release"] for a in history.activations} and r != change for r in revokes):
            raise RequestError(codes.REVOCATION_TARGET_UNKNOWN, "a release may only revoke releases that were active")
    weakening = bool(differ.weakening(entries))
    categories = control.red_zones.categories_for(differing)
    window_start = created - control.red_zones.cumulative_window_days * DAY_S
    since = history.active_at(window_start)
    cumulative = differ.diff(releases(since), candidate, patches=False) if since and since != control.release else []
    required, rule = _signatures(control, categories, weakening, mode, kind)
    return {"kind": kind, "base": control.base, "change": change, "categories": categories, "paths": len(differing),
            "diff": entries, "weakening": weakening, "cumulative": {"since": since if cumulative else "", "diff": cumulative},
            "gate_set": release.gate_set_version(hashes, candidate.read(release.HOST_TOOLS)), "revokes": revokes,
            "required_signatures": required, "signature_rule": rule}


def list_core(control: Control, kind: str, candidate: bytes, mode: str, paths=()) -> dict:
    """The core of an operator-list or Red Zone list request. `paths` are the active release's (0101 point 2)."""
    name = LIST_KINDS[kind]
    old = control.operators_bytes if kind == KIND_OPERATORS else control.red_zones_bytes
    if candidate == old:
        raise RequestError(codes.NO_CHANGE, f"{name} is the list in force")
    try:
        if kind == KIND_OPERATORS:
            new_operators, new_zones = policy.Operators.parse(candidate), control.red_zones
        else:
            new_operators, new_zones = control.operators, policy.RedZones.parse(candidate)
    except policy.BadList as exc:
        raise RequestError(codes.LIST_NOT_VALID, str(exc)) from exc
    entries = differ.diff_file(name, old, candidate)
    entries = differ.two_person_losses(control.operators, new_operators, control.red_zones, new_zones) + entries
    if kind == KIND_RED_ZONES:
        entries += differ.moved_paths(control.red_zones, new_zones, paths)
    entries = sorted(entries, key=lambda e: differ.ORDER[e["direction"]])
    category = policy.CATEGORY_OPERATORS if kind == KIND_OPERATORS else policy.CATEGORY_RED_ZONES
    weakening = bool(differ.weakening(entries))
    required, rule = _signatures(control, [category], weakening, mode, kind)
    return {"kind": kind, "base": control.base, "change": change_hash(name, candidate), "categories": [category], "paths": 1,
            "diff": entries, "weakening": weakening, "cumulative": {"since": "", "diff": []}, "gate_set": "", "revokes": [],
            "required_signatures": required, "signature_rule": rule}


def revocation_core(control: Control, history: History, candidate: bytes, mode: str) -> dict:
    try:
        value = canonical.parse(candidate)
    except canonical.NotCanonical as exc:
        raise RequestError(codes.REVOCATION_MALFORMED, str(exc)) from exc
    if not (isinstance(value, dict) and set(value) == {"schema", "release", "reason"} and value["schema"] == REVOCATION_SCHEMA
            and isinstance(value["release"], str) and isinstance(value["reason"], str) and sanitize.is_clean(value["reason"])):
        raise RequestError(codes.REVOCATION_MALFORMED, "fields")
    target = value["release"]
    if target not in {a["release"] for a in history.activations}:
        raise RequestError(codes.REVOCATION_TARGET_UNKNOWN, "only a release that was active can be revoked")
    if target == control.release:
        raise RequestError(codes.REVOCATION_OF_THE_ACTIVE_RELEASE, "confirm a new release first (0095 point 5)")
    if target in control.revocations:
        raise RequestError(codes.NO_CHANGE, "already revoked")
    entries = [{"file": f"revocations/{target}.json", "field": "", "old": "(absent)", "new": sanitize.one_line(value["reason"]),
                "direction": differ.STRONGER, "reason": "a release taken out of reach of every rollback"}]
    required, rule = _signatures(control, [policy.CATEGORY_REVOCATION], False, mode, KIND_REVOCATION)
    return {"kind": KIND_REVOCATION, "base": control.base, "change": change_hash(REVOCATION_FILE, candidate),
            "categories": [policy.CATEGORY_REVOCATION], "paths": 1, "diff": entries, "weakening": False,
            "cumulative": {"since": "", "diff": []}, "gate_set": "", "revokes": [target],
            "required_signatures": required, "signature_rule": rule}


# -- the request ------------------------------------------------------------------------------------------------------

def assemble(core: dict, evidence: dict, created: int, control: Control, mode: str, rationale: str) -> dict:
    zones = control.red_zones
    return {"schema": SCHEMA, "core": core, "evidence": evidence,
            "envelope": {"created": stamp(created), "expires": stamp(created + zones.expiry_days * DAY_S), "mode": mode,
                         "rationale": sanitize.rationale(rationale, zones.rationale_max_chars)}}


def request_hash(request: dict) -> str:
    return canonical.digest(request)


def message(request: dict, operator: str) -> bytes:
    """What the operator's key signs (0091 point 4). Everything approved is reachable from the request hash."""
    core, envelope = request["core"], request["envelope"]
    lines = [MESSAGE_HEADER, f"mode: {envelope['mode']}", f"request: {request_hash(request)}", f"change: {core['change']}",
             f"base: {core['base']}", f"expires: {envelope['expires']}", f"operator: {operator}"]
    return ("\n".join(lines) + "\n").encode("ascii")


def no_evidence() -> dict:
    return {"replay": {}, "suite": {}, "consequences": []}


def _entry_lines(e: dict) -> list[str]:
    where = e["file"] + (f" :: {e['field']}" if e["field"] else "")
    lines = [f"  - {where}: {e['old']} -> {e['new']}  [{e['reason']}]"]
    shown = e.get("patch")
    if shown:
        lines += [f"      | {line}" for line in shown["lines"]]
        if shown["cut"]:
            lines.append(f"      | ... cut here: {shown['cut']} more line(s) of this diff are not shown")
    return lines


def _case_lines(replay: dict) -> list[str]:
    """Replay cases once, grouped by what gets through; a runtime is named only where the runtimes disagree."""
    runtimes = sorted(replay)
    groups: dict[tuple[int, str], dict[str, set[str]]] = {}
    for runtime in runtimes:
        for case in replay[runtime]["cases"]:
            tail = f" ({case['test']})"
            head = case["text"][:-len(tail)] if case["text"].endswith(tail) else case["text"]
            groups.setdefault((case["case"], head), {}).setdefault(case["test"], set()).add(runtime)
    out = []
    for (_number, head), tests in sorted(groups.items()):
        names = []
        for test in sorted(tests):
            short = test[test.index("[") + 1:-1] if test.endswith("]") and "[" in test else test
            missing = [r for r in runtimes if r not in tests[test]]
            names.append(short + (f" [only on {', '.join(sorted(tests[test]))}]" if missing else ""))
        more = f", and {len(names) - TESTS_SHOWN} more" if len(names) > TESTS_SHOWN else ""
        out.append(f"  * {head}: {len(names)} test(s): {', '.join(names[:TESTS_SHOWN])}{more}")
    for runtime in runtimes:
        result = replay[runtime]
        if result["not_replayed"]:
            why = "within the time cap" if result["capped"] else f"({result['errors']} could not be set up)" if result["errors"] else ""
            out.append(f"  * [{runtime}] NOT REPLAYED {why}: {len(result['not_replayed'])} test(s): "
                       + ", ".join(result["not_replayed"][:8]) + (" ..." if len(result["not_replayed"]) > 8 else ""))
    return out


def _replayed(replay: dict) -> str:
    counts = sorted({result["passed"] for result in replay.values()})
    tests = f"{counts[0]} tests" if len(counts) == 1 else "; ".join(f"{replay[r]['passed']} tests on {r}" for r in sorted(replay))
    return f"The gate attack corpus was replayed on {len(replay)} runtime(s) ({tests}) and every case is still stopped."


def render(request: dict) -> str:
    """`request.txt`: plain ASCII any git client shows. Weakenings and what they let through come first; the
    proposer's rationale comes last, marked, with every line prefixed."""
    core, evidence, envelope = request["core"], request["evidence"], request["envelope"]
    code = canonical.short_code(request_hash(request))
    weaker = differ.weakening(core["diff"])
    out = [f"RED ZONE REQUEST {code}   kind: {core['kind']}   categories: {', '.join(core['categories'])}"]
    if envelope["mode"] == MODE_EMERGENCY:
        out.append(EMERGENCY_BANNER)
    out += [f"request: {request_hash(request)}", f"change:  {core['change']}", f"base:    {core['base']}", ""]
    if weaker:
        replay = evidence["replay"]
        cases = _case_lines(replay)
        if cases:
            out.append(f"{WEAKENS}: {len(weaker)} weakening(s). {GETS_THROUGH}")
            out += cases
            out += [f"  * {line}" for line in evidence["consequences"]]
            out.append(WEAKENINGS)
        else:
            if replay:
                why = _replayed(replay)
            elif core["kind"] in (KIND_STORE, KIND_RELEASE):
                why = "The gate attack corpus was NOT replayed against this change."
            else:
                why = "The corpus does not cover a change to this list."
            out += [f"{WEAKENS}: {len(weaker)} weakening(s).", f"{NO_CASE} {why} {WHAT_CHANGES}"]
        for e in weaker:
            out += _entry_lines(e)
        if not cases:
            out += [f"  * {line}" for line in evidence["consequences"]]
        out.append("")
    else:
        out += ["No weakening: every change is a strengthening or neutral.", ""]
    out += [f"Signatures required: {core['required_signatures']} ({core['signature_rule']})",
            f"Created {envelope['created']}; expires {envelope['expires']}. An unsigned request is rejected when it expires.", ""]
    if core["revokes"]:
        out += ["Releases this takes out of reach of every rollback: " + ", ".join(r[:16] for r in core["revokes"]), ""]
    rest = [e for e in core["diff"] if e["direction"] != differ.WEAKER]
    if rest:
        out.append("Other changes:")
        for e in rest:
            out += _entry_lines(e)
        out.append("")
    if core["cumulative"]["diff"]:
        drift = differ.weakening(core["cumulative"]["diff"])
        out.append(f"Cumulative since release {core['cumulative']['since'][:16]}: {len(drift)} weakening(s) across the releases in the window")
        for e in drift:
            out += _entry_lines(e)
        out.append("")
    if core["gate_set"]:
        out.append(f"Gate-set version of the candidate: {core['gate_set']}")
    suite = evidence["suite"]
    if suite:
        out.append(f"Factory test suite: {suite['result']} ({suite['passed']} passed, {suite['failed']} failed) at gate set {suite['gate_set'][:16]}")
    else:
        out.append("Factory test suite: not run for this request")
    out += ["", RATIONALE_MARK]
    rationale = envelope["rationale"]
    notes = [n for n, on in (("characters were escaped", rationale["escaped"]), ("cut at the length cap", rationale["truncated"])) if on]
    out.append(f"({rationale['chars']} characters sent" + (", " + ", ".join(notes) if notes else "") + ")")
    out += sanitize.block(rationale["text"], "  | ")
    lines = [line for raw in out for line in sanitize.wrap(raw)]
    return "\n".join(lines) + "\n"
