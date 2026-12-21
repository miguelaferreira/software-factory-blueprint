"""Z1's handle on the work state (0110): read it folded, and write one kind of record per commit.

`GitWork` writes signed commits to a work-state repository through its adapter; the host's refusal of a push that is
not a fast-forward is what makes a claim exclusive. `MemoryWork` applies the same record rules to a state in memory,
for simulations that are about waiting times and not about git.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from p18 import canonical
from p18.gitread import Repo
from p20 import work

# What git or the hook says to the writer that lost: the push was not a fast-forward, or another push moved the ref meanwhile.
NOT_FAST_FORWARD = ("non-fast-forward", "fetch first", "not-fast-forward", "failed to update ref", "cannot lock ref", "incorrect old value",
                    "failed to lock", "reference already exists")
RETRIES = 4
# What a reader says when the host serves a tip that is not the one it accepted or a descendant of it (0118 point 1).
TIP_WENT_BACK, HISTORY_REWRITTEN = "work-tip-went-back", "work-history-rewritten"


class WorkWriteRefused(RuntimeError):
    def __init__(self, code: str, said: str = ""):
        super().__init__(f"{code}: {said[-600:]}" if said else code)
        self.code = code


class WorkBase:
    """Record builders shared by both stores. `_write` returns False when another writer got there first."""

    clock: object

    def read(self) -> work.WorkState:
        raise NotImplementedError

    def _write(self, files: dict[str, bytes], message: str) -> bool:
        raise NotImplementedError

    def _retry(self, build: Callable[[work.WorkState], dict[str, bytes] | None], message: str) -> bool:
        """Write what `build` gives for the state as it is now; if another writer got there first, look again."""
        for _ in range(RETRIES):
            files = build(self.read())
            if files is None:
                return False
            if self._write(files, message):
                return True
        return False

    def now(self) -> int:
        return int(self.clock.now())

    # -- tasks and claims ---------------------------------------------------------------------------------------------

    def add_tasks(self, tasks: list[dict]) -> bool:
        return self._retry(lambda s: {f"tasks/{t['id']}.json": work.encode("task", id=t["id"], type=t["type"], origin=t.get("origin", "intake"),
                                                                           of=t.get("of", "")) for t in tasks if t["id"] not in s.tasks} or None,
                           f"Work items: {', '.join(t['id'] for t in tasks)[:60]}")

    def claim(self, task: str, holder: str, ttl_s: int) -> bool:
        """True if this factory now holds the task; False if another factory got there first or it is not claimable."""
        def build(state: work.WorkState):
            if not state.claimable(task):
                return None
            n = len(state.claims.get(task, [])) + 1
            return {f"claims/{task}/{n}.json": work.encode("claim", task=task, n=n, holder=holder, expires=self.now() + ttl_s)}
        return self._retry(build, f"Claim {task} for {holder}")

    def renew(self, task: str, holder: str, ttl_s: int) -> bool:
        def build(state: work.WorkState):
            claim = state.live_claim(task)
            if not claim or claim["holder"] != holder or self.now() >= claim["expires"]:
                return None
            k = claim["renewals"] + 1
            return {f"renewals/{task}/{claim['n']}/{k}.json": work.encode("renewal", task=task, n=claim["n"], k=k, expires=self.now() + ttl_s)}
        return self._retry(build, f"Renew the claim on {task}")

    def end(self, task: str, outcome: str, holder: str = "") -> bool:
        def build(state: work.WorkState):
            claim = state.live_claim(task)
            if not claim or (holder and claim["holder"] != holder):
                return None
            return {f"ended/{task}/{claim['n']}.json": work.encode("ended", task=task, n=claim["n"], outcome=outcome)}
        return self._retry(build, f"Claim on {task} ended: {outcome}")

    def expire_stale(self) -> list[str]:
        """End every claim whose expiry has passed (what the claim-expiry routine's note also does)."""
        ended = []
        for task, claims in self.read().claims.items():
            if claims and not claims[-1]["ended"] and self.now() >= claims[-1]["expires"] and self.end(task, work.OUTCOME_EXPIRED):
                ended.append(task)
        return ended

    # -- requests waiting for operators, and their inbox --------------------------------------------------------------

    def park_request(self, request: str, code: str, kind: str, operators: list[str], expires: int) -> bool:
        """`waiting/<request>` and entry 0 of every needed operator's inbox, in one commit (0113 point 3)."""
        def build(state: work.WorkState):
            files = {}
            if request not in state.waiting:
                files[f"waiting/{request}.json"] = work.encode("waiting", request=request, code=code, kind=kind, operators=sorted(operators), expires=expires)
            for operator in operators:
                if not state.inbox.get(f"{operator}/{request}"):
                    files[f"inbox/{operator}/{request}/0.json"] = self._entry(operator, request, kind, code, work.COMMANDS[0], 0)
            return files or None
        return self._retry(build, f"Request {code} waits for {', '.join(sorted(operators))}")

    def _entry(self, operator: str, subject: str, kind: str, code: str, command: str, n: int) -> bytes:
        return work.encode("inbox", operator=operator, subject=subject, kind=kind, code=code, command=command.format(code=code), n=n)

    def tell(self, operator: str, subject: str, kind: str, code: str, command: str = work.COMMANDS[0]) -> int:
        """Add the next inbox entry for (operator, subject). Returns its number, or -1 if it could not be written."""
        number = [-1]

        def build(state: work.WorkState):
            number[0] = len(state.inbox.get(f"{operator}/{subject}", []))
            return {f"inbox/{operator}/{subject}/{number[0]}.json": self._entry(operator, subject, kind, code, command, number[0])}
        return number[0] if self._retry(build, f"Tell {operator}: {kind} {code}") else -1

    def settle(self, request: str, outcome: str) -> bool:
        return self._retry(lambda s: None if request in s.settled or request not in s.waiting
                           else {f"settled/{request}.json": work.encode("settled", request=request, outcome=outcome)}, f"Request settled: {outcome}")

    # -- self-tests and the pause -------------------------------------------------------------------------------------

    def record_selftest(self, release: str, machine: str, result: str, wall_s: int) -> bool:
        def build(state: work.WorkState):
            n = len(state.selftests.get(release, [])) + 1
            return {f"selftests/{release}/{n}.json": work.encode("selftest", release=release, n=n, machine=machine, result=result, wall_s=int(wall_s))}
        return self._retry(build, f"Self-test of {release[:12]} on {machine}: {result}")

    def pause(self, scope: str, reason: str) -> bool:
        def build(state: work.WorkState):
            if state.paused(scope):
                return None
            n = len(state.pauses) + 1
            return {f"pause/{n}.json": work.encode("pause", n=n, scope=scope, reason=reason)}
        return self._retry(build, f"Pause {scope}: {reason}")

    def clear_pause(self, n: int, operator: str, sign: Callable[[bytes], str]) -> bool:
        """`sign(message)` asks the operator's presence key; only the operator's command calls this (0110 point 7)."""
        pause = self.read().pauses.get(str(n))
        if pause is None or pause["cleared"]:
            return False
        signature = sign(work.pause_clear_message(n, pause["hash"], operator))
        return self._write({f"pause-cleared/{n}.json": work.encode("pause-cleared", n=n, pause=pause["hash"], operator=operator, signature=signature)},
                           f"Pause {n} cleared by {operator}")


@dataclass
class GitWork(WorkBase):
    repository: object  # adapters.work_state.interface.WorkRepository
    writer: object  # p18.writer.StateWriter: this machine's Z1 key
    authority: Callable[[], work.Authority]
    clock: object
    _known: work.WorkState | None = field(default=None, repr=False)
    _key: str = ""
    refused: list[str] = field(default_factory=list)  # the host's words for pushes it refused
    held: list[dict] = field(default_factory=list)  # tips the host served that this reader did not follow: code, served, kept

    def read(self) -> work.WorkState:
        """Fetch, fold what was fetched, and move the reader's ref only if it folds. WorkInvalid if it does not.
        A tip that is neither the one this reader accepted last nor a descendant of it is not followed (0118 point 1)."""
        authority = self.authority()
        if authority.digest() != self._key:
            self._known, self._key = None, authority.digest()
        fetched = self.repository.fetch()
        if self._known is not None and self._known.tip == fetched:
            return self._known
        pin = self.repository.pin()
        repo = Repo(Path(pin.repository))
        accepted = self.repository.tip()
        if accepted != fetched and repo.rev(accepted) and not repo.is_ancestor(accepted, fetched):
            code = TIP_WENT_BACK if repo.is_ancestor(fetched, accepted) else HISTORY_REWRITTEN
            if not self.held or self.held[-1]["served"] != fetched:
                self.held.append({"code": code, "served": fetched, "kept": accepted})
            fetched = accepted
            if self._known is not None and self._known.tip == fetched:
                return self._known
        state = work.fold(repo, pin.root, authority, fetched, known=self._known, reader_now=self.now())
        self.repository.accept(fetched)
        self._known = state
        return state

    def _write(self, files: dict[str, bytes], message: str) -> bool:
        from p14.gitutil import scratch
        from p18.writer import build_commit
        tip = (self._known or self.read()).tip
        with scratch(Path(self.repository.url)) as sc:
            commit = build_commit(sc, tip, files, message, self.writer.private, when=self.now())
            accepted, said = self.repository.push(sc, commit)
        if accepted:
            self.read()
            return True
        self.refused.append(said)
        if any(mark in said for mark in NOT_FAST_FORWARD):
            self._known = None
            return False
        code = said.split("factory work refused: ", 1)[-1].split(":", 1)[0].split(" at ", 1)[0].strip() if "factory work refused" in said else "refused-by-git"
        raise WorkWriteRefused(code, said)


@dataclass
class MemoryWork(WorkBase):
    """The record rules of `work.py` applied in memory: no git, no signatures. For simulations only."""

    clock: object
    state: work.WorkState = field(default_factory=work.WorkState)
    authority_: work.Authority | None = None

    def read(self) -> work.WorkState:
        return self.state

    def _write(self, files: dict[str, bytes], message: str) -> bool:
        trial = self.state  # in place: a simulation writes one valid record at a time, and copying the state per write is quadratic
        found = sorted(((work.classify(path), path) for path in files),
                       key=lambda f: (work.ORDER.index(f[0][0]), len(f[1]), f[1]))
        try:
            for (kind, groups), path in found:
                work._apply(trial, kind, groups, files[path], self.now(), self.authority_, {})
        except work.WorkRefused as exc:
            raise WorkWriteRefused(exc.code, str(exc)) from exc
        trial.tip, trial.tip_time = canonical.sha256(repr(sorted(files)).encode() + self.state.tip.encode()), self.now()
        return True
