"""Automatic rollback (0070): Z1 moves the active release back, without an operator, to a release the operator
already confirmed. Only the monitor's typed ledger signal triggers it; no argument here takes text."""

from __future__ import annotations

from factory import events as ev
from p18 import apply as ap, canonical, codes, verifier
from p18.state import State


class RollbackRefused(RuntimeError):
    def __init__(self, code: str, message: str = ""):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


def report_regression(ledger, run: str, release: str, metric: str, baseline: int, observed: int) -> dict:
    """Stands in for the monitor (P19 builds the real one): the typed signal a rollback needs, written by Z1 from a
    measurement. Nothing a cell reports reaches the ledger under this source (events.TRUSTED_SOURCES are host-side)."""
    return ledger.append(run=run, source=ev.SOURCE_MONITOR, kind=ev.KIND_RELEASE_REGRESSION, release=release, metric=metric,
                         baseline=baseline, observed=observed)


def signal_from(ledger, sequence: int) -> dict:
    """The ledger entry with this sequence number, if it is the monitor's regression signal."""
    entry = next((e for e in ledger.events() if e["seq"] == sequence), None)
    if not isinstance(sequence, int) or isinstance(sequence, bool) or entry is None:
        raise RollbackRefused(codes.ROLLBACK_SIGNAL_NOT_FOUND, f"no ledger entry {sequence!r}")
    if entry["source"] != ev.SOURCE_MONITOR or entry["kind"] != ev.KIND_RELEASE_REGRESSION:
        raise RollbackRefused(codes.ROLLBACK_SIGNAL_NOT_THE_MONITORS, f"entry {sequence} is {entry['source']}/{entry['kind']}")
    data = entry["data"]
    return {"seq": entry["seq"], "hash": entry["hash"], "source": entry["source"], "kind": entry["kind"],
            "release": str(data.get("release", "")), "metric": str(data.get("metric", ""))[:80]}


def target_for(state: State) -> str:
    """The most recent earlier release a rollback may restore (0070 point 4), or ""."""
    seen = []
    for activation in reversed(state.history.activations):
        candidate = activation["release"]
        if candidate != state.control.release and candidate not in seen:
            seen.append(candidate)
            if not verifier.valid_target(state.control, state.history, candidate):
                return candidate
    return ""


def rollback(flow: ap.Flow, ledger, sequence: int) -> State:
    """Restore the previous valid release because of ledger entry `sequence`. RollbackRefused if no rule allows it."""
    state = flow.state()
    try:
        signal = signal_from(ledger, sequence)
        if signal["release"] != state.control.release:
            raise RollbackRefused(codes.ROLLBACK_FROM_ANOTHER_RELEASE, "the signal is about a release that is not active")
        target = target_for(state)
        if not target:
            raise RollbackRefused(codes.ROLLBACK_NO_VALID_TARGET, "no earlier release is confirmed, unrevoked and free of compromised keys")
    except RollbackRefused as exc:
        flow.log(ev.KIND_ROLLBACK_REFUSED, code=exc.code, signal=sequence, release=state.control.release)
        raise
    number = state.history.rollbacks + 1
    record = verifier.rollback_record(number, state.control.release, target, signal)
    effect = verifier.check_rollback(record, state.control, state.history, number)
    after = flow.commit(effect | {f"rollbacks/{number}.json": record},
                        f"Rollback {number}: {state.control.release[:12]} to {target[:12]} on ledger entry {sequence}")
    flow.log(ev.KIND_RELEASE_ROLLED_BACK, sequence=number, left=state.control.release, to=target, signal=sequence,
             signal_hash=signal["hash"], record=canonical.sha256(record))
    return after
