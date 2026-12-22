"""The work-state repository: claims, the inbox, the pause file and routine notes, folded from its history (0110, 0115).

`fold` walks the commits from the pinned root to a tip and refuses one that breaks a rule. The hook runs it on a push
(strict: any broken rule refuses the push); a scheduler runs it on what it fetched (a routine-signed commit that breaks
a rule, a time rule included, is ignored whole and listed; a scheduler writer's commit that breaks one gives no state).
What readers hold on a host without hooks, and what they do not, is in 0118. This module imports the standard library and P18's core modules only, so the
hook carries a copy.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from p18 import canonical, sshsig
from p18.gitread import GitReadError, Repo

BRANCH = "work"
REF = f"refs/heads/{BRANCH}"
ROOT_FILE = "work-root.json"
ROUTINE_WRITERS_IN_RELEASE = "extra/host/p20/routine-writers.json"
ROUTINE_WRITERS_SCHEMA = "factory.routine-writers/1"
H, NAME, N = "[0-9a-f]{64}", "[a-z0-9][a-z0-9-]{0,39}", "(?:0|[1-9][0-9]{0,8})"
ROUTINES = ("claim-expiry", "reminders", "self-test-due")
ROUTINE_LAST = "last.json"
LAYOUT = {
    "task": re.compile(rf"tasks/({NAME})\.json"),
    "claim": re.compile(rf"claims/({NAME})/({N})\.json"),
    "renewal": re.compile(rf"renewals/({NAME})/({N})/({N})\.json"),
    "ended": re.compile(rf"ended/({NAME})/({N})\.json"),
    "waiting": re.compile(rf"waiting/({H})\.json"),
    "settled": re.compile(rf"settled/({H})\.json"),
    "inbox": re.compile(rf"inbox/({NAME})/({H})/({N})\.json"),
    "selftest": re.compile(rf"selftests/({H})/({N})\.json"),
    "pause": re.compile(rf"pause/({N})\.json"),
    "pause-cleared": re.compile(rf"pause-cleared/({N})\.json"),
    "routine": re.compile(rf"routines/({'|'.join(ROUTINES)})/({NAME})\.json"),
}
ORDER = ("task", "waiting", "claim", "renewal", "ended", "inbox", "settled", "selftest", "pause", "pause-cleared", "routine")
SCHEMA = "factory.work.{}/1"
FIELDS = {
    "task": {"id", "type", "origin", "of"},
    "claim": {"task", "n", "holder", "expires"},
    "renewal": {"task", "n", "k", "expires"},
    "ended": {"task", "n", "outcome"},
    "waiting": {"request", "code", "kind", "operators", "expires"},
    "settled": {"request", "outcome"},
    "inbox": {"operator", "subject", "kind", "code", "command", "n"},
    "selftest": {"release", "n", "machine", "result", "wall_s"},
    "pause": {"n", "scope", "reason"},
    "pause-cleared": {"n", "pause", "operator", "signature"},
}
TASK_TYPES = ("feature", "test-writer", "characterisation", "docs", "stub", "refactor")
ORIGINS = ("intake", "planner")
OUTCOMES = ("done", "parked", "requeued", "expired")
OUTCOME_DONE, OUTCOME_PARKED, OUTCOME_REQUEUED, OUTCOME_EXPIRED = OUTCOMES
SETTLED = ("applied", "rejected", "expired", "lapsed")
MAX_TTL_S = 3600
CLOCK_SKEW_S = 300
# What a notification may say (0113 point 1): a kind from this list, a code, and a command from this list.
NOTICE_KINDS = ("release", "gate-store", "operator-list", "red-zone-list", "revocation", "pull-waiting", "pause-limit-passed", "release-refused",
                "pull-refused", "result-tampered", "containment-twice", "routine-paused", "pause-set")
(NOTICE_RELEASE, NOTICE_GATE_STORE, NOTICE_OPERATORS, NOTICE_RED_ZONES, NOTICE_REVOCATION, NOTICE_PULL_WAITING, NOTICE_PAUSE_LIMIT,
 NOTICE_RELEASE_REFUSED, NOTICE_PULL_REFUSED, NOTICE_RESULT_TAMPERED, NOTICE_CONTAINMENT_TWICE, NOTICE_ROUTINE_PAUSED, NOTICE_PAUSE_SET) = NOTICE_KINDS
TYPE_FEATURE, TYPE_TEST_WRITER, TYPE_CHARACTERISATION, TYPE_DOCS, TYPE_STUB, TYPE_REFACTOR = TASK_TYPES
ORIGIN_INTAKE, ORIGIN_PLANNER = ORIGINS
SETTLED_APPLIED, SETTLED_REJECTED, SETTLED_EXPIRED, SETTLED_LAPSED = SETTLED
ROUTINE_CLAIM_EXPIRY, ROUTINE_REMINDERS, ROUTINE_SELF_TEST_DUE = ROUTINES
CODE = re.compile(r"[0-9A-Z]{4}-[0-9A-Z]{4}")
COMMANDS = ("factory confirm {code}", "factory sync", "factory inbox", "factory status")
PAUSE_SCOPES = ("all", *[f"routine:{name}" for name in ROUTINES])
PAUSE_REASONS = ("operator", "circuit-breaker", "routine-run-rate", "routine-recursion")
SELFTEST_RESULTS = ("passed", "failed", "capped")
SELFTEST_PASSED, SELFTEST_FAILED, SELFTEST_CAPPED = SELFTEST_RESULTS
PAUSE_ALL = PAUSE_SCOPES[0]
PAUSE_BY_OPERATOR, PAUSE_BY_CIRCUIT_BREAKER, PAUSE_ROUTINE_RUN_RATE, PAUSE_ROUTINE_RECURSION = PAUSE_REASONS
NOTE_KINDS = {"claim-expired": {"task", "claim"}, "reminder": {"request", "operator", "n"}, "self-test-due": {"release", "slot"}}
NOTE_BY_ROUTINE = dict(zip(ROUTINES, NOTE_KINDS))
NOTE_CLAIM_EXPIRED, NOTE_REMINDER, NOTE_SELF_TEST_DUE = NOTE_KINDS
PAUSE_CLEAR_HEADER = "factory-pause-clear/1"

# refusal codes
NOT_SIGNED, OUTSIDE_LAYOUT, RECORD_CHANGED, OUTSIDE_SCOPE, MALFORMED = ("commit-not-signed-by-a-work-writer", "path-outside-the-work-layout",
                                                                        "work-record-changed", "path-outside-the-writers-scope", "work-record-malformed")
ALREADY_CLAIMED, CLAIM_NUMBER, CLAIM_NOT_EXPIRED, NO_SUCH_CLAIM, NO_SUCH_TASK = ("task-already-claimed", "claim-number-out-of-order",
                                                                              "claim-not-expired", "no-such-live-claim", "no-such-task")
TASK_NOT_CLAIMABLE, PAUSE_NOT_SIGNED, NOT_LINEAR, TIME, NOT_WAITING = ("task-not-claimable", "pause-clear-without-presence",
                                                                      "work-history-not-linear", "commit-time-not-the-hosts", "request-not-waiting")
TIME_AHEAD = "commit-time-ahead-of-the-readers-clock"
NOT_FROM_ROOT, NOTE_DISAGREES, SEQUENCE = "work-not-from-the-pinned-root", "note-disagrees-with-the-records", "record-number-out-of-order"


class WorkRefused(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


class WorkInvalid(Exception):
    def __init__(self, code: str, commit: str = "", message: str = ""):
        super().__init__(f"{code} at {commit[:10] or 'the root'}" + (f": {message}" if message else ""))
        self.code, self.commit = code, commit


@dataclass(frozen=True)
class Authority:
    """Who may write the work state, taken from the verified confirmation state (0110 point 6)."""

    signers: str  # the allowed-signers file of the writer pinned at the confirmation state's seed
    scheduler_keys: tuple[str, ...]  # `state_writers` of the operator list in force
    routine_keys: tuple[str, ...]  # named by the active confirmed release
    operators: object  # p18.policy.Operators: who can clear a pause

    @classmethod
    def of(cls, state, signers: Path | str) -> "Authority":
        view = state.release_view()
        keys: tuple[str, ...] = ()
        if ROUTINE_WRITERS_IN_RELEASE in view:
            listed = json.loads(view.read(ROUTINE_WRITERS_IN_RELEASE))
            if listed.get("schema") == ROUTINE_WRITERS_SCHEMA:
                keys = tuple(k for k in listed.get("keys", []) if isinstance(k, str) and k.startswith("ssh-ed25519 "))
        return cls(str(signers), tuple(state.control.operators.writers()), keys, state.control.operators)

    def digest(self) -> str:
        return canonical.sha256(json.dumps([Path(self.signers).read_text(), self.scheduler_keys, self.routine_keys,
                                            sorted(o.id for o in self.operators.operators)]).encode())


@dataclass
class WorkState:
    tip: str = ""
    tip_time: int = 0
    tasks: dict[str, dict] = field(default_factory=dict)
    claims: dict[str, list[dict]] = field(default_factory=dict)  # task -> claims in order, each with `ended` ("" if live)
    waiting: dict[str, dict] = field(default_factory=dict)
    settled: dict[str, str] = field(default_factory=dict)
    inbox: dict[str, list[dict]] = field(default_factory=dict)  # "<operator>/<subject>" -> entries in order, each with `time`
    selftests: dict[str, list[dict]] = field(default_factory=dict)
    selftests_due: list[dict] = field(default_factory=list)
    pauses: dict[str, dict] = field(default_factory=dict)  # n -> the record, with `cleared`
    notes: list[dict] = field(default_factory=list)  # every routine note that had effect: routine, kind, time
    ignored: list[dict] = field(default_factory=list)  # routine commits a reader skipped, with the code

    def live_claim(self, task: str) -> dict:
        """The claim that holds the task now, or an empty dict when nobody holds it."""
        claims = self.claims.get(task, [])
        return claims[-1] if claims and not claims[-1]["ended"] else {}

    def claimable(self, task: str) -> bool:
        claims = self.claims.get(task, [])
        return task in self.tasks and (not claims or claims[-1]["ended"] in (OUTCOME_REQUEUED, OUTCOME_EXPIRED))

    def paused(self, scope: str = "all") -> bool:
        return any(not p["cleared"] and p["scope"] in ("all", scope) for p in self.pauses.values())

    def open_waiting(self) -> dict[str, dict]:
        return {h: w for h, w in self.waiting.items() if h not in self.settled}


def encode(record: str, /, **fields) -> bytes:
    return canonical.encode({"schema": SCHEMA.format(record), **fields})


def note(note_kind: str, /, **fields) -> bytes:
    return canonical.encode({"schema": SCHEMA.format("note"), "kind": note_kind, **fields})


def classify(path: str) -> tuple[str, tuple[str, ...]]:
    last = re.fullmatch(rf"routines/({'|'.join(ROUTINES)})/{re.escape(ROUTINE_LAST)}", path)
    if last:  # a routine's own bookkeeping (its inputs' hash and next due time): no note, no effect
        return "routine-last", last.groups()
    for kind, pattern in LAYOUT.items():
        match = pattern.fullmatch(path)
        if match:
            return kind, tuple(match.groups())
    return "", ()


def pause_clear_message(n: int, pause_hash: str, operator: str) -> bytes:
    return f"{PAUSE_CLEAR_HEADER}\npause: {n}\nrecord: {pause_hash}\noperator: {operator}\n".encode()


def _need(condition: bool, code: str, message: str = "") -> None:
    if not condition:
        raise WorkRefused(code, message)


def _record(data: bytes, kind: str) -> dict:
    try:
        value = canonical.parse(data)
    except canonical.NotCanonical as exc:
        raise WorkRefused(MALFORMED, str(exc)) from exc
    _need(isinstance(value, dict) and value.get("schema") == SCHEMA.format(kind) and set(value) == FIELDS[kind] | {"schema"}, MALFORMED, kind)
    return value


def _int(value: object, low: int = 0) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= low


def _entries(state: WorkState, operator: str, subject: str) -> list[dict]:
    return state.inbox.setdefault(f"{operator}/{subject}", [])


def _apply(state: WorkState, kind: str, groups: tuple[str, ...], data: bytes, ctime: int, authority: Authority, pause_bytes: dict) -> None:
    """One record's rule and its effect. WorkRefused if the rule is broken."""
    if kind == "task":
        r = _record(data, kind)
        _need(r["id"] == groups[0] and r["type"] in TASK_TYPES and r["origin"] in ORIGINS and isinstance(r["of"], str), MALFORMED, "task")
        _need(not r["of"] or r["of"] in state.tasks, NO_SUCH_TASK, r["of"])
        state.tasks[r["id"]] = r
    elif kind == "claim":
        r = _record(data, kind)
        task, n = groups[0], int(groups[1])
        _need(r["task"] == task and r["n"] == n and re.fullmatch(NAME, str(r["holder"])) is not None and _int(r["expires"]), MALFORMED, "claim")
        _need(task in state.tasks, NO_SUCH_TASK, task)
        _need(not state.live_claim(task), ALREADY_CLAIMED, f"{task} is held by {state.live_claim(task).get('holder')}")
        _need(state.claimable(task), TASK_NOT_CLAIMABLE, task)
        _need(n == len(state.claims.get(task, [])) + 1, CLAIM_NUMBER, f"{task}: claim {n}")
        _need(ctime < r["expires"] <= ctime + MAX_TTL_S, MALFORMED, "a claim expires after it is made, within the longest time to live")
        state.claims.setdefault(task, []).append({"n": n, "holder": r["holder"], "expires": r["expires"], "ended": "", "time": ctime, "renewals": 0})
    elif kind == "renewal":
        r = _record(data, kind)
        task, n, k = groups[0], int(groups[1]), int(groups[2])
        claim = state.live_claim(task)
        _need(r["task"] == task and r["n"] == n and r["k"] == k and _int(r["expires"]), MALFORMED, "renewal")
        _need(bool(claim) and claim["n"] == n and ctime < claim["expires"], NO_SUCH_CLAIM, f"{task}/{n}")
        _need(k == claim["renewals"] + 1, SEQUENCE, "renewal")
        _need(ctime < r["expires"] <= ctime + MAX_TTL_S, MALFORMED, "renewal expiry")
        claim["expires"], claim["renewals"] = r["expires"], k
    elif kind == "ended":
        r = _record(data, kind)
        task, n = groups[0], int(groups[1])
        claim = state.live_claim(task)
        _need(r["task"] == task and r["n"] == n and r["outcome"] in OUTCOMES, MALFORMED, "ended")
        _need(bool(claim) and claim["n"] == n, NO_SUCH_CLAIM, f"{task}/{n}")
        _need(r["outcome"] != OUTCOME_EXPIRED or ctime >= claim["expires"], CLAIM_NOT_EXPIRED, f"{task}/{n} holds until {claim['expires']}")
        claim["ended"] = r["outcome"]
    elif kind == "waiting":
        r = _record(data, kind)
        _need(r["request"] == groups[0] and CODE.fullmatch(str(r["code"])) is not None and r["kind"] in NOTICE_KINDS and _int(r["expires"])
              and isinstance(r["operators"], list) and r["operators"] and all(re.fullmatch(NAME, str(o)) for o in r["operators"]), MALFORMED, "waiting")
        state.waiting[groups[0]] = r | {"time": ctime}
    elif kind == "settled":
        r = _record(data, kind)
        _need(r["request"] == groups[0] and r["outcome"] in SETTLED, MALFORMED, "settled")
        _need(groups[0] in state.waiting, NOT_WAITING, groups[0][:16])
        state.settled[groups[0]] = r["outcome"]
    elif kind == "inbox":
        r = _record(data, kind)
        operator, subject, n = groups[0], groups[1], int(groups[2])
        _need(r["operator"] == operator and r["subject"] == subject and r["n"] == n and r["kind"] in NOTICE_KINDS
              and CODE.fullmatch(str(r["code"])) is not None
              and r["command"] in [c.format(code=r["code"]) for c in COMMANDS], MALFORMED, "an inbox entry says a kind, a code and a command")
        _need(n == len(_entries(state, operator, subject)), SEQUENCE, "inbox")
        _entries(state, operator, subject).append({"kind": r["kind"], "code": r["code"], "command": r["command"], "n": n, "time": ctime, "by": "scheduler"})
    elif kind == "selftest":
        r = _record(data, kind)
        _need(r["release"] == groups[0] and r["n"] == int(groups[1]) and re.fullmatch(NAME, str(r["machine"])) is not None
              and r["result"] in SELFTEST_RESULTS and _int(r["wall_s"]), MALFORMED, "selftest")
        _need(r["n"] == len(state.selftests.get(groups[0], [])) + 1, SEQUENCE, "selftest")
        state.selftests.setdefault(groups[0], []).append(r | {"time": ctime})
    elif kind == "pause":
        r = _record(data, kind)
        _need(r["n"] == int(groups[0]) and r["scope"] in PAUSE_SCOPES and r["reason"] in PAUSE_REASONS, MALFORMED, "pause")
        _need(r["n"] == len(state.pauses) + 1, SEQUENCE, "pause")
        state.pauses[groups[0]] = r | {"cleared": False, "time": ctime, "hash": canonical.sha256(data)}
    elif kind == "pause-cleared":
        r = _record(data, kind)
        pause = state.pauses.get(groups[0])
        _need(pause is not None and not pause["cleared"] and r["n"] == int(groups[0]) and r["pause"] == pause["hash"], MALFORMED, "pause-cleared")
        operator = authority.operators.get(str(r["operator"]))
        _need(operator is not None, PAUSE_NOT_SIGNED, "not a listed operator")
        message, signed = pause_clear_message(r["n"], pause["hash"], operator.id), False
        for key in operator.active_keys():
            try:
                sshsig.check(str(r["signature"]), message, key.public_key, operator.id, user_verification=key.user_verification)
                signed = True
                break
            except sshsig.BadSignature:
                continue
        _need(signed, PAUSE_NOT_SIGNED, "clearing the pause needs an operator's presence signature")
        pause["cleared"] = True
    else:
        raise WorkRefused(OUTSIDE_LAYOUT, kind)


def _apply_note(state: WorkState, routine: str, name: str, data: bytes, ctime: int) -> None:
    """A routine's note has effect only where the records agree with it (0115 point 2)."""
    try:
        r = canonical.parse(data)
    except canonical.NotCanonical as exc:
        raise WorkRefused(MALFORMED, str(exc)) from exc
    kind = r.get("kind") if isinstance(r, dict) else None
    _need(kind == NOTE_BY_ROUTINE[routine] and r.get("schema") == SCHEMA.format("note") and set(r) == NOTE_KINDS[kind] | {"schema", "kind"},
          MALFORMED, "a note is one of the routine's own kind, with its fields and no other")
    if kind == "claim-expired":
        claim = state.live_claim(str(r["task"]))
        _need(bool(claim) and claim["n"] == r["claim"] and name == f"{r['task']}-{r['claim']}", NOTE_DISAGREES, "no such live claim")
        _need(ctime >= claim["expires"], CLAIM_NOT_EXPIRED, f"{r['task']}/{r['claim']} holds until {claim['expires']}")
        claim["ended"] = OUTCOME_EXPIRED
    elif kind == "reminder":
        waiting = state.open_waiting().get(str(r["request"]))
        _need(waiting is not None and r["operator"] in waiting["operators"], NOTE_DISAGREES, "no such waiting request for that operator")
        entries = _entries(state, r["operator"], r["request"])
        _need(_int(r["n"], 1) and r["n"] == len(entries), SEQUENCE, "reminder")
        entries.append({"kind": waiting["kind"], "code": waiting["code"], "command": COMMANDS[0].format(code=waiting["code"]), "n": r["n"],
                        "time": ctime, "by": routine})
    else:
        _need(re.fullmatch(H, str(r["release"])) is not None and _int(r["slot"]) and name == f"slot-{r['slot']}", MALFORMED, "self-test-due")
        state.selftests_due.append({"release": r["release"], "slot": r["slot"], "time": ctime})
    state.notes.append({"routine": routine, "kind": kind, "time": ctime})


def check_commit(repo: Repo, parent: str, commit: str, state: WorkState, authority: Authority, routine: bool, ctime: int) -> None:
    changes = repo.changes(parent, commit)
    _need(bool(changes), MALFORMED, "a commit that changes nothing")
    tree = repo.tree(commit)
    found = []
    for status, path in changes:
        kind, groups = classify(path)
        _need(bool(kind), OUTSIDE_LAYOUT, path)
        if routine:
            _need(kind in ("routine", "routine-last"), OUTSIDE_SCOPE, f"a routine writes under routines/ only, not {path}")
            _need(status == "A" or (kind == "routine-last" and status == "M"), RECORD_CHANGED, path)
        else:
            _need(kind not in ("routine", "routine-last"), OUTSIDE_SCOPE, f"only a routine writes {path}")
            _need(status == "A", RECORD_CHANGED, f"{path}: a record once committed is never changed or deleted")
        found.append((kind, groups, path))
    pause_bytes: dict = {}
    for kind, groups, path in sorted(found, key=lambda f: (ORDER.index(f[0]) if f[0] in ORDER else 99, len(f[2]), f[2])):
        data = repo.blob(tree[path])
        if kind == "routine":
            _apply_note(state, groups[0], groups[1], data, ctime)
        elif kind != "routine-last":
            _apply(state, kind, groups, data, ctime, authority, pause_bytes)


def _signer(repo: Repo, commit: str, authority: Authority) -> str:
    """"scheduler", "routine" or "" for a commit, by the key that signed it."""
    import tempfile
    if repo.signed_by(commit, Path(authority.signers), authority.scheduler_keys):
        return "scheduler"
    if authority.routine_keys:
        with tempfile.TemporaryDirectory(prefix="work-signers-") as tmp:
            signers = Path(tmp) / "allowed_signers"
            signers.write_text("".join(f"routine@factory {key}\n" for key in authority.routine_keys))
            if repo._verify(commit, signers):
                return "routine"
    return ""


def _copy(state: WorkState) -> WorkState:
    return WorkState(**json.loads(json.dumps(state.__dict__)))


def fold(repo: Repo, root: str, authority: Authority, tip: str = "", *, strict: bool = False, now: int | None = None, new_after: str = "",
         known: WorkState | None = None, reader_now: int | None = None) -> WorkState:
    """The work state at `tip`, folded from the pinned root (or from `known`, a state folded earlier under the same
    authority). `now` is the receiving host's clock, for the commits after `new_after`. `reader_now` is a reader's own
    clock: no commit it folds may be dated ahead of it (0118 points 3 to 5)."""
    tip = tip or repo.rev(REF)
    try:
        if not tip or not repo.rev(root) or (tip != root and not repo.is_ancestor(root, tip)):
            raise WorkRefused(NOT_FROM_ROOT, "the tip does not descend from the pinned root")
        _need(not repo.parents(root) and set(repo.tree(root)) == {ROOT_FILE}, NOT_FROM_ROOT, "the root holds the root file only")
        state = WorkState(tip=root, tip_time=0)  # the root is made by hand, on the operator's clock
        if known and known.tip and repo.rev(known.tip) and (known.tip == tip or repo.is_ancestor(known.tip, tip)) and repo.is_ancestor(root, known.tip):
            state = _copy(known)
        fresh = {c for c, _p, _t in repo.commits(new_after, tip)} if new_after and repo.is_ancestor(new_after, tip) else set()
        previous = state.tip
        commits = repo.commits(previous, tip)
        signers: dict[str, str] = {}

        def signer(commit: str) -> str:
            if commit not in signers:
                signers[commit] = _signer(repo, commit, authority)
            return signers[commit]

        def latest_a_routine_may_say(index: int) -> int | None:
            """The earlier of the reader's clock and the time of the next commit a scheduler writer signed."""
            bounds = [reader_now] if reader_now is not None else []
            bounds += [t for c, _p, t in commits[index + 1:] if signer(c) == "scheduler"][:1]
            return min(bounds) if bounds else None

        for index, (commit, parents, ctime) in enumerate(commits):
            code = ""
            try:
                _need(parents == [previous], NOT_LINEAR, "every commit has exactly one parent")
                who = signer(commit)
                _need(bool(who), NOT_SIGNED, commit[:10])
                at_the_host = now is None or commit not in fresh or abs(ctime - now) <= CLOCK_SKEW_S
                if who == "routine":
                    try:
                        _need(ctime >= state.tip_time, TIME, "a routine's commit is not older than the last scheduler commit")
                        _need(at_the_host, TIME, f"{abs(ctime - (now or 0))} s from the host's clock")
                        latest = latest_a_routine_may_say(index)
                        _need(latest is None or ctime <= latest + CLOCK_SKEW_S, TIME_AHEAD, f"{ctime - (latest or 0)} s ahead")
                        trial = _copy(state)
                        check_commit(repo, previous, commit, trial, authority, True, ctime)
                        state = trial
                    except WorkRefused as exc:
                        if strict:
                            raise
                        code = exc.code
                else:
                    _need(ctime >= state.tip_time, TIME, "commit times do not go back")
                    _need(at_the_host, TIME, f"{abs(ctime - (now or 0))} s from the host's clock")
                    _need(reader_now is None or ctime <= reader_now + CLOCK_SKEW_S, TIME_AHEAD, f"{ctime - (reader_now or 0)} s ahead")
                    check_commit(repo, previous, commit, state, authority, False, ctime)
                    state.tip_time = ctime  # only a scheduler writer's commit moves the time the next one is ordered against
            except WorkRefused as exc:
                raise WorkInvalid(exc.code, commit, str(exc)) from exc
            if code:
                state.ignored.append({"commit": commit, "code": code, "time": ctime})
            previous, state.tip = commit, commit
        return state
    except GitReadError as exc:
        raise WorkInvalid("work-state-unreadable", "", str(exc)) from exc
    except WorkRefused as exc:
        raise WorkInvalid(exc.code, "", str(exc)) from exc
