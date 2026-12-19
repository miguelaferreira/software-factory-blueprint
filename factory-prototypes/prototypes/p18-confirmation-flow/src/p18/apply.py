"""Z1's write side of the confirmation flow: build a request, record a confirmation or a rejection, apply (0066, 0069).

Every function here ends in one commit through the state writer, which the state repository's hook checks again with
its own copy of the verifier. Apply writes only what the verifier's `expected_effect` says, then the gate store is
installed from the release tree the state holds, by hash.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path

from factory import events as ev
from p14.store import ROOT, GateStore
from p18 import canonical, codes, release, request as rq, verifier
from p18.active import StateStore
from p18.gitread import Files
from p18.state import POSTHOC_SCHEMA, REJECTION_SCHEMA, State
from p18.writer import StateWriter, write


@dataclass
class Flow:
    """Z1's handle on one factory state: where it is, who writes it, and the ledger its steps are logged in."""

    repository: object  # adapters.state.interface.StateRepository
    writer: StateWriter
    store: StateStore
    ledger: object | None = None
    run: str = "confirmation"

    def log(self, kind: str, **data) -> None:
        if self.ledger is not None:
            self.ledger.append(run=self.run, source=ev.SOURCE_CONFIRMATION, kind=kind, **data)

    def state(self) -> State:
        return self.store.read()

    def commit(self, files: dict[str, bytes], message: str, when: int | None = None) -> State:
        write(self.repository, self.writer, self.state().tip, files, message, when=when)
        return self.state()


def _request_files(request: dict) -> dict[str, bytes]:
    request_hash = rq.request_hash(request)
    return {f"requests/{request_hash}/request.json": canonical.encode(request),
            f"requests/{request_hash}/request.txt": rq.render(request).encode("ascii")}


def propose_release(flow: Flow, tree: dict[str, bytes], rationale: str = "", *, mode: str = rq.MODE_NORMAL, evidence=None,
                    now: int | None = None) -> str:
    """Commit a candidate release tree and the request for it. `evidence(core)` is called once the core is known, so a
    replay runs only for a weakening request (0067 point 6). Returns the request hash."""
    now = int(time.time()) if now is None else now
    state = flow.state()
    core = rq.release_core(state.control, state.history, Files(tree), verifier.releases_of(state.repo, state.tip), now, mode)
    request = rq.assemble(core, evidence(core) if evidence else rq.no_evidence(), now, state.control, mode, rationale)
    files = _request_files(request)
    if not state.release_view(core["change"]).entries:
        files |= {f"releases/{core['change']}/{name}": data for name, data in tree.items()}
    flow.commit(files, f"Request {canonical.short_code(rq.request_hash(request))}: {core['kind']}")
    return _logged(flow, request)


def propose_change(flow: Flow, kind: str, candidate: bytes, rationale: str = "", *, mode: str = rq.MODE_NORMAL,
                   now: int | None = None) -> str:
    """Commit a candidate operator list, Red Zone list or revocation, and the request for it."""
    now = int(time.time()) if now is None else now
    state = flow.state()
    if kind == rq.KIND_REVOCATION:
        core, name = rq.revocation_core(state.control, state.history, candidate, mode), rq.REVOCATION_FILE
    else:
        core, name = rq.list_core(state.control, kind, candidate, mode, list(state.release_view().entries)), rq.LIST_KINDS[kind]
    request = rq.assemble(core, rq.no_evidence(), now, state.control, mode, rationale)
    files = _request_files(request)
    path = f"changes/{core['change']}/{name}"
    if path not in state.repo.tree(state.tip):
        files[path] = candidate
    flow.commit(files, f"Request {canonical.short_code(rq.request_hash(request))}: {kind}")
    return _logged(flow, request)


def revocation(release_id: str, reason: str) -> bytes:
    return canonical.encode({"schema": rq.REVOCATION_SCHEMA, "release": release_id, "reason": reason})


def _logged(flow: Flow, request: dict) -> str:
    request_hash = rq.request_hash(request)
    core = request["core"]
    flow.log(ev.KIND_REQUEST_BUILT, request=request_hash, code=canonical.short_code(request_hash), request_kind=core["kind"],
             categories=core["categories"], weakening=core["weakening"], required=core["required_signatures"],
             mode=request["envelope"]["mode"], change=core["change"], base=core["base"])
    return request_hash


def load(flow: Flow, request_hash: str) -> dict:
    state = flow.state()
    return verifier.load_request(state.repo, state.tip, request_hash)


def record_confirmation(flow: Flow, request_hash: str, operator: str, signature: str, now: int | None = None) -> None:
    """Commit one operator's signature over a request. The verifier is run here first, as any reader will run it."""
    state = flow.state()
    at = int(time.time()) if now is None else now
    request = verifier.check_request(state.repo, state.tip, state.control, state.history, request_hash, at)
    record = verifier.confirmation_record(request, operator, signature)
    found = verifier.check_confirmation(record, request, state.control, state.history.counters, operator)
    flow.commit({f"confirmations/{request_hash}/{operator}.json": record},
                f"Confirmation of {canonical.short_code(request_hash)} by {operator}")
    flow.log(ev.KIND_CONFIRMATION_RECORDED, request=request_hash, operator=operator, key=found["key"], counter=found["counter"],
             flags=found["flags"])


def reject(flow: Flow, request_hash: str, reason: str = "rejected by the operator", now: int | None = None) -> None:
    """One action, no presence needed: an agent can already only block (0068 point 5)."""
    record = canonical.encode({"schema": REJECTION_SCHEMA, "request": request_hash, "reason": reason})
    flow.commit({f"rejections/{request_hash}.json": record}, f"Rejection of {canonical.short_code(request_hash)}")
    flow.log(ev.KIND_REQUEST_REJECTED, request=request_hash, reason=reason)


def apply(flow: Flow, request_hash: str, now: int | None = None) -> State:
    """Apply a confirmed request: one commit with exactly the verifier's expected effect. Refused otherwise."""
    state = flow.state()
    at = int(time.time()) if now is None else now
    request, confirmations = verifier.verify(state.repo, state.tip, state.control, state.history, request_hash, at)
    effect = verifier.expected_effect(state.repo, state.tip, state.control, request, confirmations)
    after = flow.commit(effect, f"Apply {canonical.short_code(request_hash)}: {request['core']['kind']}")
    core, mode = request["core"], request["envelope"]["mode"]
    flow.log(ev.KIND_REQUEST_APPLIED, request=request_hash, request_kind=core["kind"], mode=mode, change=core["change"],
             operators=[c["operator"] for c in confirmations], gate_set=core["gate_set"], commit=after.tip)
    for target in core["revokes"]:
        flow.log(ev.KIND_RELEASE_REVOKED, release=target, request=request_hash)
    if mode == rq.MODE_EMERGENCY:
        flow.log(ev.KIND_EMERGENCY_BYPASS, request=request_hash, change=core["change"], operators=[c["operator"] for c in confirmations])
    return after


def record_posthoc(flow: Flow, request_hash: str, replay: dict, suite: dict) -> None:
    """The result of the runs an emergency bypass skipped (0071 point 7)."""
    record = canonical.encode({"schema": POSTHOC_SCHEMA, "request": request_hash, "replay": replay, "suite": suite})
    flow.commit({f"posthoc/{request_hash}.json": record}, f"Post-hoc runs for {canonical.short_code(request_hash)}")
    flow.log(ev.KIND_POSTHOC_RUN, request=request_hash, cases=sum(len(r["cases"]) for r in replay.values()))


def install(flow: Flow, destination: Path, code_root: Path = ROOT) -> GateStore:
    """Install the gate store of the active confirmed release, and nothing else, from the bytes the state holds. Every
    installed file is read back and compared with the release tree's hash."""
    state = flow.state()
    view = state.release_view()
    wanted = {name[len(release.STORE):]: digest for name, digest in view.hashes().items() if name.startswith(release.STORE)}
    store = GateStore.install_files({name: view.read(release.STORE + name) for name in wanted}, destination, code_root)
    found = {name: hashlib.sha256(data).hexdigest() for name, data in store.files().items()}
    if found != wanted:
        raise verifier.Refused(codes.INSTALLED_STORE_DIFFERS, "what was written is not the release's store")
    flow.log(ev.KIND_STORE_INSTALLED, release=state.control.release, gate_set=state.gate_set, files=len(wanted), path=str(destination))
    return store
