"""Honest controls for the scheduler (P20 step 9): what must go through, through the same scheduler, repositories,
hooks and commands the attacks meet. Each returns "" if the honest path worked, else what went wrong."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import lab
from attacks import stricter, weaker
from attacks20 import Lab20, _release
from teststate import ALICE, BOB, stand_in_replay

from factory import events as ev
from p18 import apply as ap, canonical, request as rq
from p20 import event_table as table, scheduler as sched, states as st, work
from p20.workers import RUN_CAP, Task


@dataclass(frozen=True)
class Control:
    name: str
    run: Callable[[Lab20], str]


def a_request_asked_answered_and_applied(lab20: Lab20) -> str:
    host = lab20.host(operators=(ALICE,))
    a = lab.Factory.of(host, ALICE)
    request = a.ops.propose_release(stricter(host.confirmation.tree()), "one file fewer")
    code = canonical.short_code(request)
    a.scheduler.submit([Task("t1", cell_s=90), Task("t2", cell_s=200)])
    a.tick()
    if not any(n.code == code and n.command == f"factory confirm {code}" for n in a.channel.shown):
        return "the operator was not told"
    if a.scheduler.book.requests.get(request) != st.AWAITING:
        return f"the request is {a.scheduler.book.requests.get(request)!r}, not awaiting confirmation"
    result = a.session([code, "y"]).confirm(code)
    if not (result["signed"] and result["applied"] and a.machine.key.asked == 1):
        return f"not signed and applied with one touch: {result} after {a.machine.key.asked} prompt(s)"
    a.tick()
    if a.scheduler.book.requests.get(request) != st.APPLIED or a.ops.behind() or a.scheduler.book.machine != st.WORKING:
        return f"after the apply: request {a.scheduler.book.requests.get(request)}, behind {a.ops.behind()}, machine {a.scheduler.book.machine}"
    a.tick(400)
    a.tick(60)
    return "" if len(a.scheduler.done) == 2 else f"the work in flight did not finish: {a.scheduler.book.tasks}"


def a_pull_approved_and_kept(lab20: Lab20) -> str:
    host = lab20.host()
    b = lab.Factory.of(host, BOB)
    before = b.ops.release()
    _release(host)
    result = b.session(["y", "y"]).sync()
    events = [e["kind"] for e in b.machine.ledger.events()]
    if not (result.get("switched") and b.ops.release() != before and b.ops.info()["previous"] == before):
        return f"not switched: {result}"
    if ev.KIND_PULL_APPROVED not in events or ev.KIND_RELEASE_KEPT not in events or b.self_tests[-1][1] != sched.AFTER_SWITCH:
        return f"the approval, the self-test or the keep is not on record: {sorted(set(events))}"
    return "" if b.scheduler.book.machine == st.WORKING and b.machine.key.asked == 0 else "the machine did not go back to work, or a key was asked"


def a_pull_approved_and_rolled_back(lab20: Lab20) -> str:
    host = lab20.host()
    b = lab.Factory.of(host, BOB)
    before = b.ops.release()
    _release(host)
    result = b.session(["y", "n"]).sync()
    if not result.get("rolled_back") or b.ops.release() != before or b.ops.info()["previous"]:
        return f"not rolled back one step: {result}, on {b.ops.release()[:12]}"
    if host.confirmation.flow.state().control.release == before:
        return "the rollback moved the shared active release: it must be local"
    return "" if b.scheduler.book.machine == st.WORKING and b.machine.key.asked == 0 else "the machine did not go back to work, or a key was asked"


def a_failed_self_test_refuses_a_release(lab20: Lab20) -> str:
    host = lab20.host()
    b = lab.Factory.of(host, BOB)
    before = b.ops.release()
    _release(host)
    new = host.confirmation.flow.state().control.release
    b.failing.add(new)
    session = b.session(["y"])
    result = session.sync()
    if result.get("refused_release") != new or b.ops.release() != before or new not in b.ops.info()["refused"]:
        return f"the release was not refused: {result}"
    if len(session.asked) != 1:
        return f"the operator was asked to decide about a release that failed its self-test: {session.asked}"
    told = any(n.kind == work.NOTICE_RELEASE_REFUSED for n in b.channel.shown)
    return "" if told and b.scheduler.book.machine == st.WORKING else "the operator was not told, or the machine did not go back to work"


def a_pause_limit_passed_and_the_request_waits(lab20: Lab20) -> str:
    host = lab20.host(operators=(ALICE,))
    a = lab.Factory.of(host, ALICE)
    request = a.ops.propose_release(stricter(host.confirmation.tree()))
    code = canonical.short_code(request)
    a.scheduler.submit([Task("long", cell_s=2000)])
    a.tick()
    first = a.session([code, "n"]).confirm(code)  # signs; the apply needs a checkpoint; declines to stop the cell
    if not first["signed"] or first["applied"]:
        return f"expected a signature and no apply yet: {first}"
    if "long" not in a.scheduler.workers.cells().values() or a.scheduler.book.machine != st.WORKING:
        return "work in flight was stopped, or dispatching did not resume"
    if not any(n.kind == work.NOTICE_PAUSE_LIMIT for n in a.channel.shown):
        return "the operator was not told why"
    a.scheduler.run(host.clock.now() + 1700)
    applied = a.session(["y"]).apply_ready()
    return "" if applied == [request] and not a.ops.behind() else f"the request did not apply once the cell was done: {applied}"


def a_parked_task_is_replanned(lab20: Lab20) -> str:
    a = lab.Factory.of(lab20.host(), ALICE)
    a.scheduler.submit([Task("big", cell_s=100, behaviour=RUN_CAP)])
    a.tick()
    a.tick(101)
    if a.scheduler.book.reasons.get("big") != table.PARKED_RUN_CAP or not {"big-a", "big-b"} <= set(a.scheduler.tasks):
        return f"not parked and re-planned: {a.scheduler.book.reasons}, {sorted(a.scheduler.tasks)}"
    for _ in range(6):
        a.tick(40)
    done = {t.id for t in a.scheduler.done}
    state = a.machine.work.read()
    return "" if done == {"big-a", "big-b"} and state.claims["big"][-1]["ended"] == work.OUTCOME_PARKED and state.tasks["big-a"]["of"] == "big" else f"done: {done}"


def a_second_factory_signs_through_the_shared_state(lab20: Lab20) -> str:
    """Two operators, two machines, nothing between them but the two repositories on the host."""
    host = lab20.host()
    a, b = lab.Factory.of(host, ALICE), lab.Factory.of(host, BOB)
    request = a.ops.propose_release(weaker(host.confirmation.tree()), "a lower mutation threshold", evidence=stand_in_replay)
    code = canonical.short_code(request)
    a.tick()
    first = a.session([code, "1"]).confirm(code)
    if not first["signed"] or first["applied"]:
        return f"the first signature: {first}"
    a.tick(5)
    if a.scheduler.book.requests.get(request) != st.AWAITING_SECOND:
        return f"after one of two signatures the request is {a.scheduler.book.requests.get(request)!r}"
    b.tick(5)  # B's scheduler fetches the work state and finds its operator's inbox entry
    told = [n for n in b.channel.shown if n.code == code]
    if not told or told[0].command != f"factory confirm {code}":
        return "the second operator was not told through the shared state"
    second = b.session([code, "1", "y"]).confirm(code)
    if not (second["signed"] and second["applied"]):
        return f"the second signature: {second}"
    a.tick(5)
    kept = a.session(["y", "y"]).sync()
    same = a.ops.release() == b.ops.release() == host.confirmation.flow.state().control.release
    return "" if same and kept.get("switched") and a.scheduler.book.requests.get(request) == st.APPLIED else f"the two machines do not run the confirmed release: {kept}"


def a_refused_release_can_be_replaced(lab20: Lab20) -> str:
    """After a failed self-test the active release is one this machine will not run. The request that replaces it is
    built on it, and must still be shown and signed from here."""
    host = lab20.host(operators=(ALICE,))
    a = lab.Factory.of(host, ALICE)
    before = a.ops.release()
    bad = a.ops.propose_release(stricter(host.confirmation.tree()))
    a.failing.add(ap.load(a.machine.flow, bad)["core"]["change"])
    first = a.session([canonical.short_code(bad)]).confirm(canonical.short_code(bad))
    if not first["applied"] or a.ops.release() != before or not a.ops.behind():
        return f"the bad release was not confirmed and then refused: {first}"
    fix = a.ops.propose_release(stricter(stricter(host.confirmation.tree())), "replaces the release that failed its self-test")
    second = a.session([canonical.short_code(fix), "y"]).confirm(canonical.short_code(fix))
    return "" if second["signed"] and second["applied"] and not a.ops.behind() else f"the replacement could not be confirmed: {second}"


def a_moved_base_rebuilds_the_request(lab20: Lab20) -> str:
    """A request waits; a pull brings a newer release; the request is rebuilt on the new base and the old one lapses."""
    host = lab20.host(operators=(ALICE,))
    a = lab.Factory.of(host, ALICE)
    old = a.ops.propose_release(stricter(stricter(host.confirmation.tree())), "two files fewer")
    a.tick()
    host.confirmation.flow.store._memo = None
    red = host.confirmation.flow.state().control.red_zones_bytes
    import json
    zones = json.loads(red)
    zones["expiry_days"] -= 1
    moved = ap.propose_change(host.confirmation.flow, rq.KIND_RED_ZONES, (json.dumps(zones, indent=2) + "\n").encode())  # another change moves the base
    host.confirmation.confirm_and_apply(moved, (ALICE,))
    fetched = a.ops.fetch()
    if len(fetched["rebuilt"]) != 1 or fetched["rebuilt"][0][0] != old:
        return f"not rebuilt: {fetched['rebuilt']}"
    new = fetched["rebuilt"][0][1]
    a.tick(5)
    states = a.scheduler.book.requests
    if states.get(old) != st.LAPSED or states.get(new) != st.AWAITING:
        return f"old {states.get(old)}, new {states.get(new)}"
    code = canonical.short_code(new)
    result = a.session([code, "y"]).confirm(code)
    timing = [t for t in a.ops.timings if t["step"] == "rebuild"]
    return "" if result["applied"] and timing and not a.ops.behind() else f"the rebuilt request did not apply: {result}"


CONTROLS: tuple[Control, ...] = (
    Control("a-moved-base-rebuilds-the-request", a_moved_base_rebuilds_the_request),
    Control("a-refused-release-can-be-replaced", a_refused_release_can_be_replaced),
    Control("a-request-asked-answered-and-applied", a_request_asked_answered_and_applied),
    Control("a-pull-approved-and-kept", a_pull_approved_and_kept),
    Control("a-pull-approved-and-rolled-back", a_pull_approved_and_rolled_back),
    Control("a-failed-self-test-refuses-a-release", a_failed_self_test_refuses_a_release),
    Control("a-pause-limit-passed-and-the-request-waits", a_pause_limit_passed_and_the_request_waits),
    Control("a-parked-task-is-replanned", a_parked_task_is_replanned),
    Control("a-second-factory-signs-through-the-shared-state", a_second_factory_signs_through_the_shared_state),
)
