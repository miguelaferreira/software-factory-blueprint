"""The confirmation verifier (0094 point 1): may this request be applied, at this state, now?

One module, four callers: apply, the gate runner's start check, the state repository's hook and the protected
remote's hook. It trusts nothing in a request but what it recomputes from the change and the base, and nothing in a
confirmation but a presence signature by a listed key over this exact request. It has no test mode: a test key is a
key in a test operator list, and it is refused here like any other key when it carries no presence.
"""

from __future__ import annotations

import json

from p18 import canonical, codes, policy, release, request as rq, sanitize, sshsig
from p18.gitread import Files, Repo, View

ACTIVE_FILE, ACTIVE_SCHEMA = "active.json", "factory.active/1"
CONFIRMATION_SCHEMA, APPLIED_SCHEMA, ROLLBACK_SCHEMA = "factory.confirmation/1", "factory.applied/1", "factory.rollback/1"
SIGNAL_SOURCE, SIGNAL_KIND = "monitor", "release-regression"  # 0095 point 3; the same strings as shared/factory/events.py
HEX64 = frozenset("0123456789abcdef")


class Refused(Exception):
    """Why the verifier says no. `code` is stable and is what corpus cases name."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


def is_hash(text: object) -> bool:
    return isinstance(text, str) and len(text) == 64 and set(text) <= HEX64


def active_record(release_id: str, gate_set: str, kind: str, by: str, sequence: int) -> bytes:
    return canonical.encode({"schema": ACTIVE_SCHEMA, "release": release_id, "gate_set": gate_set,
                             "justified_by": {"kind": kind, "id": by}, "sequence": sequence})


def parse_active(data: bytes) -> dict:
    try:
        value = canonical.parse(data)
    except canonical.NotCanonical as exc:
        raise Refused(codes.ACTIVE_MALFORMED, str(exc)) from exc
    if not (isinstance(value, dict) and set(value) == {"schema", "release", "gate_set", "justified_by", "sequence"}
            and value["schema"] == ACTIVE_SCHEMA and isinstance(value["justified_by"], dict)
            and set(value["justified_by"]) == {"kind", "id"} and isinstance(value["sequence"], int)):
        raise Refused(codes.ACTIVE_MALFORMED, "fields")
    return value


def releases_of(repo: Repo, commit: str):
    """`releases(id)`: the view of a release tree as the state holds it at `commit`; an empty view for no release."""
    return lambda release_id: View.of(repo, commit, f"releases/{release_id}/") if release_id else Files({})


# -- a request ----------------------------------------------------------------------------------------------------------

def load_request(repo: Repo, commit: str, request_hash: str) -> dict:
    """The request stored under `requests/<hash>/`, if its bytes are canonical, sit under their own hash and the text
    beside them is their rendering."""
    tree = repo.tree(commit)
    path = f"requests/{request_hash}/request.json"
    if path not in tree:
        raise Refused(codes.REQUEST_NOT_FOUND, request_hash[:16])
    data = repo.blob(tree[path])
    try:
        request = canonical.parse(data)
    except canonical.NotCanonical as exc:
        raise Refused(codes.REQUEST_NOT_CANONICAL, str(exc)) from exc
    if canonical.sha256(data) != request_hash:
        raise Refused(codes.REQUEST_HASH_MISMATCH, "the file does not sit under its own hash")
    check_shape(request)
    text = f"requests/{request_hash}/request.txt"
    if text not in tree or repo.blob(tree[text]) != rq.render(request).encode("ascii"):
        raise Refused(codes.REQUEST_TEXT_MISMATCH, "request.txt is not the rendering of request.json")
    return request


def _clean(value: object, limit: int = 4000) -> bool:
    return isinstance(value, str) and len(value) <= limit and sanitize.is_clean(value)


def check_shape(request: object) -> None:
    """Everything `render` and the checks below read has the type it is read as, and no string can hide text."""
    def need(condition: bool, what: str) -> None:
        if not condition:
            raise Refused(codes.REQUEST_MALFORMED, what)
    need(isinstance(request, dict) and set(request) == {"schema", "core", "evidence", "envelope"} and request["schema"] == rq.SCHEMA, "top level")
    core, evidence, envelope = request["core"], request["evidence"], request["envelope"]
    need(isinstance(core, dict) and isinstance(evidence, dict) and isinstance(envelope, dict), "parts")
    need(set(envelope) == {"created", "expires", "mode", "rationale"} and envelope["mode"] in (rq.MODE_NORMAL, rq.MODE_EMERGENCY), "envelope")
    rationale = envelope["rationale"]
    need(isinstance(rationale, dict) and set(rationale) == {"text", "sha256", "chars", "escaped", "truncated"}
         and _clean(rationale["text"]) and is_hash(rationale["sha256"]) and isinstance(rationale["chars"], int)
         and isinstance(rationale["escaped"], bool) and isinstance(rationale["truncated"], bool), "rationale")
    need(set(evidence) == {"replay", "suite", "consequences"} and isinstance(evidence["replay"], dict)
         and isinstance(evidence["suite"], dict) and isinstance(evidence["consequences"], list)
         and all(_clean(c, 600) for c in evidence["consequences"]), "evidence")
    for runtime, result in evidence["replay"].items():
        need(_clean(runtime, 40) and isinstance(result, dict)
             and set(result) == {"release", "gate_set", "cases", "not_replayed", "passed", "errors", "wall_ms", "cached", "capped"}
             and is_hash(result["release"]) and is_hash(result["gate_set"]) and isinstance(result["cases"], list) and isinstance(result["not_replayed"], list)
             and all(isinstance(c, dict) and set(c) == {"case", "test", "text"} and isinstance(c["case"], int)
                     and _clean(c["test"], 300) and _clean(c["text"], 600) for c in result["cases"])
             and all(_clean(t, 300) for t in result["not_replayed"])
             and all(isinstance(result[k], int) and not isinstance(result[k], bool) for k in ("passed", "errors", "wall_ms"))
             and isinstance(result["cached"], bool) and isinstance(result["capped"], bool), f"replay for {runtime!r}")
    suite = evidence["suite"]
    need(not suite or (set(suite) == {"result", "passed", "failed", "release", "gate_set"} and suite["result"] in ("passed", "failed")
                       and isinstance(suite["passed"], int) and isinstance(suite["failed"], int) and is_hash(suite["release"])
                       and is_hash(suite["gate_set"])), "suite")
    need(isinstance(core.get("diff"), list) and isinstance(core.get("cumulative"), dict), "core")


def recompute_core(repo: Repo, commit: str, control: rq.Control, history: rq.History, request: dict) -> dict:
    """The core as Z1 must have built it from the change the state holds at `commit` and the control state given."""
    core, envelope = request["core"], request["envelope"]
    kind, change, mode = core.get("kind"), core.get("change"), envelope["mode"]
    if not is_hash(change):
        raise Refused(codes.REQUEST_MALFORMED, "change")
    created = rq.seconds(envelope["created"])
    tree = repo.tree(commit)
    try:
        if kind in (rq.KIND_STORE, rq.KIND_RELEASE):
            candidate = View.of(repo, commit, f"releases/{change}/")
            if not candidate.entries:
                raise Refused(codes.CHANGE_NOT_FOUND, f"releases/{change[:16]}")
            return rq.release_core(control, history, candidate, releases_of(repo, commit), created, mode)
        name = rq.LIST_KINDS.get(kind, rq.REVOCATION_FILE if kind == rq.KIND_REVOCATION else "")
        path = f"changes/{change}/{name}"
        if not name or path not in tree:
            raise Refused(codes.CHANGE_NOT_FOUND, path)
        data = repo.blob(tree[path])
        if kind == rq.KIND_REVOCATION:
            return rq.revocation_core(control, history, data, mode)
        return rq.list_core(control, kind, data, mode, list(View.of(repo, commit, f"releases/{control.release}/").entries))
    except rq.RequestError as exc:
        raise Refused(exc.code, exc.message) from exc


def check_request(repo: Repo, commit: str, control: rq.Control, history: rq.History, request_hash: str, at: int) -> dict:
    """The request, if it is what Z1 would build from the change and this control state, and it has not expired."""
    request = load_request(repo, commit, request_hash)
    core, envelope, evidence = request["core"], request["envelope"], request["evidence"]
    if request_hash in history.applied:
        raise Refused(codes.ALREADY_APPLIED, request_hash[:16])
    if request_hash in history.rejected:
        raise Refused(codes.REQUEST_REJECTED, request_hash[:16])
    if core.get("base") != control.base:
        raise Refused(codes.BASE_MOVED, "the request was built against another control state")
    if recompute_core(repo, commit, control, history, request) != core:
        raise Refused(codes.REQUEST_NOT_RECOMPUTED, "the core is not what the change and the base give")
    zones = control.red_zones
    created, expires = rq.seconds(envelope["created"]), rq.seconds(envelope["expires"])
    if expires != created + zones.expiry_days * rq.DAY_S:
        raise Refused(codes.REQUEST_MALFORMED, "the expiry is not the policy's")
    if len(envelope["rationale"]["text"]) > zones.rationale_max_chars:
        raise Refused(codes.REQUEST_MALFORMED, "the rationale is over the cap")
    if at >= expires:
        raise Refused(codes.REQUEST_EXPIRED, envelope["expires"])
    if at < created - 300:
        raise Refused(codes.REQUEST_MALFORMED, "created in the future")
    # 0108: evidence names the whole tree it is about. Two candidates with one store and one runner share a gate set, so
    # the gate set alone lets a result for another `extra/` through. Still Z1's word (gap G3).
    for about, result in list(evidence["replay"].items()) + ([("suite", evidence["suite"])] if evidence["suite"] else []):
        if result["gate_set"] != core["gate_set"]:
            raise Refused(codes.EVIDENCE_FOR_ANOTHER_GATE_SET, about)
        if result["release"] != core["change"]:
            raise Refused(codes.EVIDENCE_FOR_ANOTHER_RELEASE, about)
    needs_replay = core["weakening"] and core["kind"] in (rq.KIND_STORE, rq.KIND_RELEASE) and envelope["mode"] == rq.MODE_NORMAL
    if needs_replay and not evidence["replay"]:
        raise Refused(codes.WEAKENING_WITHOUT_REPLAY, "a weakening request carries the corpus replay, or is an emergency")
    return request


# -- a confirmation -----------------------------------------------------------------------------------------------------

def confirmation_record(request: dict, operator: str, signature: str) -> bytes:
    return canonical.encode({"schema": CONFIRMATION_SCHEMA, "request": rq.request_hash(request), "operator": operator,
                             "message": rq.message(request, operator).decode("ascii"), "signature": signature})


def check_confirmation(data: bytes, request: dict, control: rq.Control, counters: dict[str, int], operator_in_path: str) -> dict:
    """{operator, key, counter, flags} if the record is one operator's presence signature over this request."""
    try:
        record = canonical.parse(data)
    except canonical.NotCanonical as exc:
        raise Refused(codes.CONFIRMATION_MALFORMED, str(exc)) from exc
    if not (isinstance(record, dict) and set(record) == {"schema", "request", "operator", "message", "signature"}
            and record["schema"] == CONFIRMATION_SCHEMA and all(isinstance(record[k], str) for k in record)):
        raise Refused(codes.CONFIRMATION_MALFORMED, "fields")
    operator_id = record["operator"]
    if operator_id != operator_in_path or record["request"] != rq.request_hash(request):
        raise Refused(codes.CONFIRMATION_FOR_ANOTHER_REQUEST, "the record is filed under a request or operator it does not name")
    wanted = rq.message(request, operator_id)
    if record["message"].encode("ascii", "replace") != wanted:
        raise Refused(codes.CONFIRMATION_FOR_ANOTHER_REQUEST, "the signed message is not this request's")
    operator = control.operators.get(operator_id)
    if operator is None:
        raise Refused(codes.OPERATOR_NOT_LISTED, operator_id)
    if not set(request["core"]["categories"]) <= set(operator.categories):
        raise Refused(codes.OPERATOR_LACKS_CATEGORY, f"{operator_id}: {sorted(set(request['core']['categories']) - set(operator.categories))}")
    try:
        parsed = sshsig.parse(record["signature"])
    except sshsig.BadSignature as exc:
        raise Refused(exc.code, str(exc)) from exc
    key = next((k for k in operator.active_keys() if k.fingerprint == parsed.fingerprint), None)
    if key is None:
        raise Refused(codes.KEY_NOT_LISTED, f"{parsed.fingerprint} is not an active key of {operator_id}")
    try:
        signature = sshsig.check(record["signature"], wanted, key.public_key, f"{operator_id}@factory", user_verification=key.user_verification)
    except sshsig.BadSignature as exc:
        raise Refused(exc.code, str(exc)) from exc
    if key.counter == policy.COUNTER_MONOTONIC and signature.counter <= counters.get(key.fingerprint, -1):
        raise Refused(codes.COUNTER_NOT_HIGHER, f"{signature.counter} after {counters.get(key.fingerprint)}")
    return {"operator": operator_id, "key": key.fingerprint, "counter": signature.counter, "flags": signature.flags}


def confirmations_of(repo: Repo, commit: str, request_hash: str) -> dict[str, bytes]:
    prefix = f"confirmations/{request_hash}/"
    return {p[len(prefix):-len(".json")]: repo.blob(s) for p, s in repo.tree(commit).items() if p.startswith(prefix) and p.endswith(".json")}


def verify(repo: Repo, commit: str, control: rq.Control, history: rq.History, request_hash: str, at: int) -> tuple[dict, list[dict]]:
    """(the request, the confirmations that count) if the request may be applied at `commit`; Refused otherwise."""
    request = check_request(repo, commit, control, history, request_hash, at)
    counted: dict[str, dict] = {}
    problems = []
    for operator, data in sorted(confirmations_of(repo, commit, request_hash).items()):
        try:
            found = check_confirmation(data, request, control, {}, operator)  # counters were checked when each record came in
        except Refused as exc:
            problems.append(exc)
            continue
        counted.setdefault(found["operator"], found)  # per operator: two keys of one operator count once
    required = request["core"]["required_signatures"]
    if len(counted) < required:
        raise Refused(codes.NOT_ENOUGH_SIGNATURES, f"{len(counted)} of {required} operators" + (f"; {problems[0]}" if problems else ""))
    return request, [counted[o] for o in sorted(counted)]


# -- what an apply or a rollback writes -----------------------------------------------------------------------------------

def applied_record(request: dict, confirmations: list[dict]) -> bytes:
    return canonical.encode({"schema": APPLIED_SCHEMA, "request": rq.request_hash(request), "kind": request["core"]["kind"],
                             "mode": request["envelope"]["mode"],
                             "confirmations": [{"operator": c["operator"], "key": c["key"]} for c in confirmations]})


def revocation_record(release_id: str, by: str) -> bytes:
    return canonical.encode({"schema": "factory.revoked/1", "release": release_id, "by": by})


def expected_effect(repo: Repo, commit: str, control: rq.Control, request: dict, confirmations: list[dict]) -> dict[str, bytes]:
    """Every path the apply of this request writes, and its bytes. The state hook compares a commit with exactly this."""
    core, request_hash = request["core"], rq.request_hash(request)
    effect = {f"applied/{request_hash}.json": applied_record(request, confirmations)}
    kind = core["kind"]
    if kind in (rq.KIND_STORE, rq.KIND_RELEASE):
        effect[ACTIVE_FILE] = active_record(core["change"], core["gate_set"], "request", request_hash, control.active["sequence"] + 1)
    elif kind in rq.LIST_KINDS:
        name = rq.LIST_KINDS[kind]
        effect[name] = repo.blob(repo.tree(commit)[f"changes/{core['change']}/{name}"])
    for target in core["revokes"]:
        if target not in control.revocations:
            effect[f"revocations/{target}.json"] = revocation_record(target, request_hash)
    return effect


def rollback_record(sequence: int, left: str, target: str, signal: dict) -> bytes:
    return canonical.encode({"schema": ROLLBACK_SCHEMA, "sequence": sequence, "from": left, "to": target, "signal": signal})


def previous_release(history: rq.History) -> tuple[str, str]:
    """(the one release a rollback may restore, "") or ("", why there is none): the release that was active just
    before the current one became active by a request (0102 point 1)."""
    if len(history.activations) < 2:
        return "", codes.ROLLBACK_NO_VALID_TARGET
    if history.activations[-1]["by"].startswith("rollback:"):
        return "", codes.ROLLBACK_AFTER_A_ROLLBACK
    return history.activations[-2]["release"], ""


def valid_target(control: rq.Control, history: rq.History, target: str) -> str:
    """"" if a rollback may restore `target` (0095 point 2 as 0102 leaves it), else why not."""
    behind = history.keys_behind(target)
    if not behind:
        return codes.ROLLBACK_TARGET_NEVER_ACTIVE
    if target in control.revocations:
        return codes.ROLLBACK_TARGET_REVOKED
    compromised = control.operators.compromised()
    if all(keys & compromised for keys in behind):  # every confirmation of it rests on a key since found compromised
        return codes.ROLLBACK_TARGET_RESTS_ON_A_COMPROMISED_KEY
    if target in history.left_by_rollback():
        return codes.ROLLBACK_TARGET_WAS_ROLLED_BACK_FROM
    previous, why = previous_release(history)
    if why:
        return why
    if target != previous:
        return codes.ROLLBACK_NOT_TO_THE_PREVIOUS_RELEASE
    return ""


def check_rollback(data: bytes, control: rq.Control, history: rq.History, sequence_in_path: int) -> dict[str, bytes]:
    """The effect of a rollback record, if it is one the rules allow (0095)."""
    try:
        record = canonical.parse(data)
    except canonical.NotCanonical as exc:
        raise Refused(codes.ROLLBACK_MALFORMED, str(exc)) from exc
    if not (isinstance(record, dict) and set(record) == {"schema", "sequence", "from", "to", "signal"} and record["schema"] == ROLLBACK_SCHEMA
            and isinstance(record["signal"], dict) and set(record["signal"]) == {"seq", "hash", "source", "kind", "release", "metric"}):
        raise Refused(codes.ROLLBACK_MALFORMED, "fields")
    signal = record["signal"]
    if record["sequence"] != sequence_in_path or sequence_in_path != history.rollbacks + 1:
        raise Refused(codes.ROLLBACK_MALFORMED, "sequence")
    if signal["source"] != SIGNAL_SOURCE or signal["kind"] != SIGNAL_KIND or not is_hash(signal["hash"]) or not isinstance(signal["seq"], int):
        raise Refused(codes.ROLLBACK_SIGNAL_NOT_THE_MONITORS, f"{signal.get('source')}/{signal.get('kind')}")
    if record["from"] != control.release or signal["release"] != control.release:
        raise Refused(codes.ROLLBACK_FROM_ANOTHER_RELEASE, "the signal is about a release that is not active")
    target = record["to"]
    if not is_hash(target) or target == control.release:
        raise Refused(codes.ROLLBACK_MALFORMED, "target")
    why = valid_target(control, history, target)
    if why:
        raise Refused(why, target[:16])
    gate_set = next(a["gate_set"] for a in history.activations if a["release"] == target)
    return {ACTIVE_FILE: active_record(target, gate_set, "rollback", str(sequence_in_path), control.active["sequence"] + 1)}


def read_json(data: bytes) -> object:
    return json.loads(data)


__all__ = ["Refused", "verify", "check_request", "check_confirmation", "expected_effect", "check_rollback", "valid_target",
           "release", "policy"]
