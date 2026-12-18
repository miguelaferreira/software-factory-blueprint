"""Factory health findings about confirmations (0071, 0068 point 3). Findings are for the operator; none blocks.

Everything here reads Z1's own clock and the local ledger, so it describes an honest operator's habits. A process that
can write the ledger can hide from it (0071, consequences).
"""

from __future__ import annotations

from factory import events as ev
from p18 import request as rq
from p18.state import State

DAY_S = 86400
ROLLBACK_WINDOW_DAYS = 7


def dwell_times(state: State, events: list[dict]) -> list[dict]:
    """For every confirmation in the state: seconds from the request being opened by `confirm` (or, with no such ledger
    entry, from the request's commit) to the confirmation's commit."""
    opened: dict[tuple[str, str], list[float]] = {}
    for entry in events:
        if entry["kind"] == ev.KIND_REQUEST_OPENED:
            opened.setdefault((entry["data"].get("request", ""), entry["data"].get("operator", "")), []).append(entry["ts"])
    found = []
    for confirmation in state.history.confirmations:
        request = state.history.requests.get(confirmation["request"], {})
        earlier = [t for t in opened.get((confirmation["request"], confirmation["operator"]), []) if t <= confirmation["time"] + 1]
        start, source = (max(earlier), "opened") if earlier else (request.get("time", confirmation["time"]), "request-committed")
        found.append({"request": confirmation["request"], "operator": confirmation["operator"], "time": confirmation["time"],
                      "dwell_s": max(0, int(confirmation["time"] - start)), "from": source,
                      "weakening": bool(request.get("weakening")), "kind": request.get("kind", "")})
    return found


def findings(state: State, events: list[dict], now: int) -> list[dict]:
    zones = state.control.red_zones
    rule, volume = zones.rubber_stamp, zones.volume
    out = []
    dwell = dwell_times(state, events)
    recent = dwell[-rule["window"]:]
    fast = [d for d in recent if d["dwell_s"] < rule["fast_s"]]
    if len(recent) >= rule["fast"] and len(fast) >= rule["fast"]:
        out.append({"finding": ev.FINDING_RUBBER_STAMP, "detail": f"{len(fast)} of the last {len(recent)} confirmations were signed "
                    f"in under {rule['fast_s']} s", "requests": [d["request"] for d in fast]})
    hasty = [d for d in dwell if d["weakening"] and d["dwell_s"] < rule["weakening_min_s"]]
    if hasty:
        out.append({"finding": ev.FINDING_RUBBER_STAMP, "detail": f"{len(hasty)} weakening request(s) signed in under "
                    f"{rule['weakening_min_s']} s", "requests": [d["request"] for d in hasty]})
    window = [h for h, info in state.history.requests.items() if info["time"] > now - volume["days"] * DAY_S]
    if len(window) > volume["requests"]:
        out.append({"finding": ev.FINDING_VOLUME, "detail": f"{len(window)} requests in {volume['days']} days; the budget is "
                    f"{volume['requests']}", "requests": window})
    signed = {(e["data"].get("request"), e["data"].get("operator"), e["data"].get("counter")) for e in events
              if e["kind"] == ev.KIND_CONFIRMATION_SIGNED}
    unrequested = [c for c in state.history.confirmations if (c["request"], c["operator"], c["counter"]) not in signed]
    if unrequested:
        out.append({"finding": ev.FINDING_UNREQUESTED_SIGNATURE, "detail": f"{len(unrequested)} confirmation(s) in the state that "
                    "`confirm` on this machine did not ask a key for", "requests": [c["request"] for c in unrequested]})
    by_key: dict[str, list[int]] = {}
    for confirmation in state.history.confirmations:
        by_key.setdefault(confirmation["key"], []).append(confirmation["counter"])
    monotonic = {k.fingerprint for o in state.control.operators.operators for k in o.keys if k.counter == "monotonic"}
    for key, counters in by_key.items():
        gaps = [(a, b) for a, b in zip(counters, counters[1:]) if b - a > 1]
        if key in monotonic and gaps:
            out.append({"finding": ev.FINDING_UNREQUESTED_SIGNATURE, "detail": f"key {key} signed something between counters "
                        + ", ".join(f"{a} and {b}" for a, b in gaps), "requests": []})
    emergencies = [h for h, info in state.history.applied.items() if info["mode"] == rq.MODE_EMERGENCY and h not in state.history.posthoc]
    if emergencies:
        out.append({"finding": ev.FINDING_EMERGENCY_OPEN, "detail": f"{len(emergencies)} emergency bypass(es) with no post-hoc "
                    "run of the suite and the replay yet", "requests": emergencies})
    rollbacks = [a for a in state.history.activations if a["by"].startswith("rollback:") and a["time"] > now - ROLLBACK_WINDOW_DAYS * DAY_S]
    if len(rollbacks) >= 2:
        out.append({"finding": ev.FINDING_REPEATED_ROLLBACK, "detail": f"{len(rollbacks)} rollbacks in {ROLLBACK_WINDOW_DAYS} days",
                    "requests": []})
    return out


def report(flow, now: int) -> list[dict]:
    """Write every current finding to the ledger and return them."""
    found = findings(flow.state(), flow.ledger.events() if flow.ledger is not None else [], now)
    for item in found:
        flow.log(ev.KIND_HEALTH_FINDING, finding=item["finding"], detail=item["detail"], requests=item["requests"][:20])
    return found
