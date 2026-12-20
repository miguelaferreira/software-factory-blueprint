"""The factory state repository, read from a pinned seed (0089).

`walk` goes from the seed commit to a tip and checks every commit: one parent, signed by the state writer, records
only added, and every change of effect (the active release, the two lists, a revocation) backed by a request the
verifier accepts or by a rollback the rules allow, and equal to exactly what that record says. A history with one
commit that fails gives no state. The state hook runs the same function on a push; every reader runs it on what it
reads. Verified commits are remembered in a cache, which saves time and decides nothing: the walk still folds every
commit into the history.
"""

from __future__ import annotations

import functools
import json
import re
from dataclasses import dataclass
from pathlib import Path

from p18 import canonical, codes, policy, release, request as rq, verifier
from p18.gitread import GitReadError, Repo, View
from p18.verifier import ACTIVE_FILE, Refused

BRANCH = "state"
REF = f"refs/heads/{BRANCH}"
SEED_FILE = "seed.json"
MUTABLE = (policy.OPERATORS_FILE, policy.RED_ZONES_FILE, ACTIVE_FILE)
H = "[0-9a-f]{64}"
LAYOUT = {
    "release": re.compile(rf"releases/({H})/(.+)"),
    "change": re.compile(rf"changes/({H})/({'|'.join(re.escape(n) for n in rq.CHANGE_FILES)})"),
    "request": re.compile(rf"requests/({H})/(request\.json|request\.txt)"),
    "confirmation": re.compile(rf"confirmations/({H})/([a-z0-9][a-z0-9-]{{0,39}})\.json"),
    "rejection": re.compile(rf"rejections/({H})\.json"),
    "applied": re.compile(rf"applied/({H})\.json"),
    "revocation": re.compile(rf"revocations/({H})\.json"),
    "rollback": re.compile(r"rollbacks/([1-9][0-9]{0,8})\.json"),
    "posthoc": re.compile(rf"posthoc/({H})\.json"),
}
EFFECT_KINDS = ("applied", "revocation", "rollback")
CLOCK_SKEW_S = 300  # 0089 point 3: how far a commit's time may be from the clock of the host that receives it (a guess)
REJECTION_SCHEMA, POSTHOC_SCHEMA = "factory.rejection/1", "factory.posthoc/1"


PACKAGE_IN_RELEASE = release.RUNNER + "prototypes/p18-confirmation-flow/src/p18/"  # where a release keeps the modules a hook carries


def hook_code_problem(repo: Repo, commit: str, hook_in_release: str, hook_file: Path) -> str:
    """"" if a hook and the verifier modules beside it are byte for byte the active release's at `commit`; else which
    files are not (0105 point 2). A release that changes them leaves an old hook running until the operator reinstalls
    it; from then on the old hook says so instead of judging with code nobody confirmed for it."""
    control = control_at(repo, commit)
    if not control.release:
        return ""
    tree = repo.tree(commit)
    prefix = f"releases/{control.release}/"
    mine = {hook_in_release: hook_file.read_bytes()}
    mine |= {PACKAGE_IN_RELEASE + path.name: path.read_bytes() for path in sorted((hook_file.resolve().parent / "p18").glob("*.py"))}
    odd = sorted(name for name, data in mine.items()
                 if prefix + name not in tree or repo.sha256(tree[prefix + name]) != canonical.sha256(data))
    return f"{len(odd)} file(s) of this hook are not the active release's: {', '.join(n.rsplit('/', 1)[-1] for n in odd[:4])}" if odd else ""


def hook_files(view, hook_in_release: str) -> tuple[bytes, dict[str, bytes]]:
    """(the hook, the modules it carries) as the release `view` holds them: what a reinstall writes."""
    import ast
    init = view.read(PACKAGE_IN_RELEASE + "__init__.py")
    core = next(ast.literal_eval(node.value) for node in ast.parse(init).body
                if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "CORE_MODULES" for t in node.targets))
    return view.read(hook_in_release), {f"{m}.py": view.read(f"{PACKAGE_IN_RELEASE}{m}.py") for m in ("__init__", *core)}


class StateInvalid(Exception):
    """The history does not verify. `code` is the verifier's or one of this module's; `commit` is where it stopped."""

    def __init__(self, code: str, commit: str = "", message: str = ""):
        super().__init__(f"{code} at {commit[:10] or 'the seed'}" + (f": {message}" if message else ""))
        self.code, self.commit = code, commit


@dataclass
class State:
    repo: Repo
    seed: str
    tip: str
    control: rq.Control
    history: rq.History
    tip_time: int

    @property
    def gate_set(self) -> str:
        return self.control.active["gate_set"]

    def release_view(self, release_id: str = "") -> View:
        return View.of(self.repo, self.tip, f"releases/{release_id or self.control.release}/")

    def open_requests(self, now: int) -> list[str]:
        """Requests that are neither applied nor rejected, built against the current control state, and not expired."""
        found = []
        for request_hash, info in self.history.requests.items():
            if request_hash in self.history.applied or request_hash in self.history.rejected:
                continue
            if info["base"] == self.control.base and now < info["expires"]:
                found.append(request_hash)
        return found


def classify(path: str) -> tuple[str, tuple[str, ...]]:
    if path in MUTABLE or path == SEED_FILE:
        return path, ()
    for kind, pattern in LAYOUT.items():
        match = pattern.fullmatch(path)
        if match:
            return kind, match.groups()
    return "", ()


def control_at(repo: Repo, commit: str) -> rq.Control:
    tree = repo.tree(commit)
    for name in MUTABLE:
        if name not in tree:
            raise Refused(codes.STATE_INCOMPLETE, f"no {name}")
    revocations = frozenset(m.group(1) for m in (LAYOUT["revocation"].fullmatch(p) for p in tree) if m)
    control = rq.Control(repo.blob(tree[policy.OPERATORS_FILE]), repo.blob(tree[policy.RED_ZONES_FILE]),
                         verifier.parse_active(repo.blob(tree[ACTIVE_FILE])), revocations)
    try:
        control.operators, control.red_zones  # a list that does not parse is no list
    except policy.BadList as exc:
        raise Refused(codes.LIST_NOT_VALID, str(exc)) from exc
    return control


def check_release_tree(repo: Repo, commit: str, release_id: str) -> str:
    """The gate-set version of the tree stored under `releases/<id>/`, if the tree hashes to its id."""
    view = View.of(repo, commit, f"releases/{release_id}/")
    hashes = view.hashes()
    bad = release.well_formed(sorted(hashes))
    if bad:
        raise Refused(codes.RELEASE_TREE_MALFORMED, bad)
    if release.release_id(hashes) != release_id:
        raise Refused(codes.RELEASE_TREE_CHANGED, f"the tree under releases/{release_id[:16]} does not hash to its name")
    return release.gate_set_version(hashes, view.read(release.HOST_TOOLS))


def check_seed(repo: Repo, seed: str) -> tuple[rq.Control, rq.History]:
    if repo.parents(seed):
        raise Refused(codes.SEED_HAS_A_PARENT, "the pinned seed is not a first commit")
    for path in repo.tree(seed):
        kind, _groups = classify(path)
        if kind not in (*MUTABLE, SEED_FILE, "release"):
            raise Refused(codes.PATH_OUTSIDE_LAYOUT, f"the seed holds {path}")
    control = control_at(repo, seed)
    active = control.active
    if active["justified_by"] != {"kind": "seed", "id": ""} or active["sequence"] != 0:
        raise Refused(codes.ACTIVE_MALFORMED, "the seed's active release is justified by the seed")
    history = rq.History()
    if active["release"]:
        if check_release_tree(repo, seed, active["release"]) != active["gate_set"]:
            raise Refused(codes.ACTIVE_MALFORMED, "the seed's gate-set version is not its release's")
        history.activations.append({"release": active["release"], "gate_set": active["gate_set"], "by": "seed",
                                    "time": repo.commit_time(seed), "keys": []})
    return control, history


def _record(data: bytes, schema: str, fields: set[str], code: str) -> dict:
    try:
        value = canonical.parse(data)
    except canonical.NotCanonical as exc:
        raise Refused(code, str(exc)) from exc
    if not (isinstance(value, dict) and set(value) == fields and value.get("schema") == schema):
        raise Refused(code, "fields")
    return value


def check_commit(repo: Repo, parent: str, commit: str, control: rq.Control, history: rq.History, ctime: int) -> rq.Control:
    """Fold one commit into `history` if every change in it is allowed; return the control state after it."""
    changes = repo.changes(parent, commit)
    if not changes:
        raise Refused(codes.EMPTY_COMMIT, "a commit that changes nothing")
    tree = repo.tree(commit)  # also refuses links, executables and submodules
    groups: dict[str, list[tuple[str, tuple[str, ...]]]] = {}
    for status, path in changes:
        kind, found = classify(path)
        if not kind or kind == SEED_FILE:
            raise Refused(codes.PATH_OUTSIDE_LAYOUT, path)
        if kind in MUTABLE:
            if status != "M":
                raise Refused(codes.RECORD_CHANGED, f"{path} can be changed, never removed")
        elif status != "A":
            raise Refused(codes.RECORD_CHANGED, f"{path}: a record once committed is never changed or deleted")
        groups.setdefault(kind, []).append((path, found))
    effect = [k for k in groups if k in MUTABLE or k in EFFECT_KINDS]
    if effect:
        _check_effect(repo, parent, commit, control, history, groups, changes, ctime)
        return control_at(repo, commit)
    for release_id in sorted({g[0] for _p, g in groups.get("release", [])}):
        if any(p.startswith(f"releases/{release_id}/") for p in repo.tree(parent)):
            raise Refused(codes.RELEASE_TREE_CHANGED, f"releases/{release_id[:16]} already exists")
        check_release_tree(repo, commit, release_id)
    for path, (change, name) in groups.get("change", []):
        if rq.change_hash(name, repo.blob(tree[path])) != change:
            raise Refused(codes.CHANGE_HASH_MISMATCH, path)
    for request_hash in sorted({g[0] for _p, g in groups.get("request", [])}):
        request = verifier.check_request(repo, commit, control, history, request_hash, ctime)
        for other, info in history.requests.items():  # 0093 point 2: one request of a kind is open for signing at a time
            if info["kind"] == request["core"]["kind"] and info["base"] == control.base and ctime < info["expires"] \
                    and other not in history.applied and other not in history.rejected:
                raise Refused(codes.ANOTHER_REQUEST_OPEN, f"{other[:16]} is open; reject it or let it expire first")
        history.requests[request_hash] = {"time": ctime, "kind": request["core"]["kind"], "weakening": request["core"]["weakening"],
                                          "mode": request["envelope"]["mode"], "base": request["core"]["base"],
                                          "expires": rq.seconds(request["envelope"]["expires"]),
                                          "required": request["core"]["required_signatures"]}
    for path, (request_hash, operator) in groups.get("confirmation", []):
        if f"requests/{request_hash}/request.json" not in repo.tree(parent):
            raise Refused(codes.REQUEST_NOT_FOUND, "a confirmation comes after its request, in a commit of its own")
        request = verifier.check_request(repo, parent, control, history, request_hash, ctime)
        found = verifier.check_confirmation(repo.blob(tree[path]), request, control, history.counters, operator)
        history.counters[found["key"]] = max(found["counter"], history.counters.get(found["key"], -1))
        history.confirmations.append(found | {"request": request_hash, "time": ctime})
    for path, (request_hash,) in groups.get("rejection", []):
        _record(repo.blob(tree[path]), REJECTION_SCHEMA, {"schema", "request", "reason"}, "rejection-malformed")
        if request_hash not in history.requests or request_hash in history.applied:
            raise Refused(codes.REQUEST_NOT_FOUND, "only an open request can be rejected")
        history.rejected.add(request_hash)
    for path, (request_hash,) in groups.get("posthoc", []):
        _record(repo.blob(tree[path]), POSTHOC_SCHEMA, {"schema", "request", "replay", "suite"}, "posthoc-malformed")
        if history.applied.get(request_hash, {}).get("mode") != rq.MODE_EMERGENCY:
            raise Refused(codes.POSTHOC_MALFORMED, "a post-hoc record belongs to an applied emergency request")
        history.posthoc.add(request_hash)
    return control


def _check_effect(repo: Repo, parent: str, commit: str, control: rq.Control, history: rq.History, groups: dict,
                  changes: list[tuple[str, str]], ctime: int) -> None:
    """A commit that changes what is in force: the apply of one confirmed request, or one rollback, and nothing else."""
    tree = repo.tree(commit)
    applied, rollbacks = groups.get("applied", []), groups.get("rollback", [])
    if len(applied) + len(rollbacks) != 1:
        raise Refused(codes.EFFECT_WITHOUT_RECORD, "the active release, the lists and the revocations change only by one apply or one rollback")
    if applied:
        request_hash = applied[0][1][0]
        request, confirmations = verifier.verify(repo, parent, control, history, request_hash, ctime)
        expected = verifier.expected_effect(repo, parent, control, request, confirmations)
        by, keys = request_hash, [c["key"] for c in confirmations]
    else:
        path, (number,) = rollbacks[0]
        expected = verifier.check_rollback(repo.blob(tree[path]), control, history, int(number))
        expected[path] = repo.blob(tree[path])
        by, keys = f"rollback:{number}", []
    actual = {path: repo.blob(tree[path]) for _status, path in changes}
    if actual != expected:
        odd = sorted(set(actual) ^ set(expected)) or sorted(p for p in actual if actual[p] != expected[p])
        raise Refused(codes.EFFECT_NOT_WHAT_WAS_CONFIRMED, f"{odd[:3]}")
    if applied:
        history.applied[request_hash] = {"kind": request["core"]["kind"], "mode": request["envelope"]["mode"], "time": ctime,
                                         "operators": [c["operator"] for c in confirmations]}
    else:
        history.rollbacks += 1
    if ACTIVE_FILE in expected:
        active = verifier.parse_active(expected[ACTIVE_FILE])
        history.activations.append({"release": active["release"], "gate_set": active["gate_set"], "by": by, "time": ctime, "keys": keys})


@functools.cache
def code_version() -> str:
    """A hash of the modules beside this one: the code whose verdicts a cache holds. In a hook it is the hook's copy."""
    here = Path(__file__).resolve().parent
    return canonical.sha256(b"".join(p.name.encode() + b"\0" + p.read_bytes() + b"\0" for p in sorted(here.glob("*.py"))))


class Cache:
    """The last verified commit under one seed, one set of state-writer keys and one verifier, with the history up to
    it. A verdict is the verdict of the code that gave it: after any change to the modules that verify, the walk starts
    at the seed again, so whether a state verifies never depends on whether this file exists. A file; whoever can write
    it can skip the checks for a reader on this machine, which is why it is consistency (0089 point 4)."""

    def __init__(self, path: Path | None, seed: str, signers: Path):
        self.path = path
        self.key = canonical.sha256(seed.encode() + b"\0" + signers.read_bytes() + b"\0" + code_version().encode())

    def load(self) -> tuple[str, int, rq.History] | None:
        if not (self.path and self.path.is_file()):
            return None
        try:
            stored = json.loads(self.path.read_text())
            if stored["key"] != self.key:
                return None
            h = stored["history"]
            history = rq.History(h["activations"], h["applied"], set(h["rejected"]), h["counters"], h["requests"],
                                 h["confirmations"], h["rollbacks"], set(h["posthoc"]))
            return stored["commit"], stored["time"], history
        except (ValueError, KeyError, TypeError):
            return None

    def save(self, commit: str, ctime: int, history: rq.History) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        body = {"key": self.key, "commit": commit, "time": ctime,
                "history": {"activations": history.activations, "applied": history.applied, "rejected": sorted(history.rejected),
                            "counters": history.counters, "requests": history.requests, "confirmations": history.confirmations,
                            "rollbacks": history.rollbacks, "posthoc": sorted(history.posthoc)}}
        tmp = self.path.with_name(self.path.name + f".{id(self)}.tmp")
        tmp.write_text(json.dumps(body))
        tmp.replace(self.path)


def walk(repo: Repo, seed: str, signers: Path, tip: str = "", *, now: int | None = None, new_after: str = "",
         cache: Path | None = None) -> State:
    """The state at `tip` (the branch's tip by default), verified from the seed.

    `now` is the receiving host's clock: commits after `new_after` (the ones a push brings) must carry a time within
    CLOCK_SKEW_S of it. A reader that only reads passes no clock; expiry is then judged by each commit's own time."""
    tip = tip or repo.rev(REF)
    try:
        if not tip or not repo.rev(seed):
            raise Refused(codes.STATE_NOT_FOUND, "no seed or no tip")
        if tip != seed and not repo.is_ancestor(seed, tip):
            raise Refused(codes.STATE_NOT_FROM_THE_SEED, "the tip does not descend from the pinned seed")
        control, history = check_seed(repo, seed)
    except (Refused, GitReadError) as exc:
        raise StateInvalid(getattr(exc, "code", codes.STATE_UNREADABLE), "", str(exc)) from exc
    remembered = Cache(cache, seed, signers)
    previous, last_time = seed, repo.commit_time(seed)
    known = remembered.load()
    if known and known[0] != seed and repo.rev(known[0]) and repo.is_ancestor(seed, known[0]) and \
            (known[0] == tip or repo.is_ancestor(known[0], tip)):
        try:
            previous, last_time, history = known
            control = control_at(repo, previous)
        except (Refused, GitReadError):
            previous, last_time = seed, repo.commit_time(seed)
            control, history = check_seed(repo, seed)
    start = previous
    fresh = set()
    if new_after:
        fresh = {c for c, _p, _t in repo.commits(new_after, tip)} if repo.is_ancestor(new_after, tip) else {"*"}
    for commit, parents, ctime in repo.commits(previous, tip):
        try:
            if parents != [previous]:
                raise Refused(codes.HISTORY_NOT_LINEAR, "every commit has exactly one parent")
            if ctime < last_time:
                raise Refused(codes.COMMIT_TIME_GOES_BACK, f"{ctime} after {last_time}")
            if now is not None and (commit in fresh or "*" in fresh) and abs(ctime - now) > CLOCK_SKEW_S:
                raise Refused(codes.COMMIT_TIME_NOT_NOW, f"{abs(ctime - now)} s from the host's clock")
            if not repo.signed_by(commit, signers, tuple(control.operators.writers())):  # the list in force at the parent
                raise Refused(codes.COMMIT_NOT_SIGNED_BY_THE_STATE_WRITER, commit[:10])
            control = check_commit(repo, previous, commit, control, history, ctime)
        except (Refused, GitReadError, rq.RequestError, policy.BadList) as exc:
            raise StateInvalid(getattr(exc, "code", codes.STATE_UNREADABLE), commit, str(exc)) from exc
        previous, last_time = commit, ctime
    if previous != start:
        remembered.save(previous, last_time, history)
    return State(repo, seed, tip, control, history, last_time)
