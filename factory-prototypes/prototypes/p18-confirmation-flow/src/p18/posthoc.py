"""The runs an emergency bypass skipped, made afterwards (0096 point 7): the corpus replay and the factory suite against
the release that is now active, committed as `posthoc/<request>.json`. Until that record exists, health keeps a finding
open; if it lists a case that now merges, the finding says so."""

from __future__ import annotations

from pathlib import Path

from p18 import apply as ap, replay, request as rq


def run(flow: ap.Flow, request_hash: str, runtimes: list[str], cache_dir: Path, *, replay_fn=replay.cached, suite_fn=replay.suite) -> dict:
    state = flow.state()
    if state.history.applied.get(request_hash, {}).get("mode") != rq.MODE_EMERGENCY:
        raise ValueError("post-hoc runs belong to an applied emergency request")
    request = ap.load(flow, request_hash)
    view = state.release_view(request["core"]["change"])
    tree = {name: view.read(name) for name in view.entries}
    results = {runtime: replay_fn(tree, runtime, cache_dir, flow.ledger) for runtime in runtimes}
    suite = suite_fn(tree)
    ap.record_posthoc(flow, request_hash, results, suite)
    return {"replay": results, "suite": suite}
