"""The gateway session for P11 (operator step; record `p11-metered-calls-through-its-own-gateway-session`).

    ANTHROPIC_API_KEY=... python -m p11.gateway_session --cap 3      # the pilot
    ANTHROPIC_API_KEY=... python -m p11.gateway_session --cap 35     # the full run

This is the only P11 process that holds the provider key. It runs the shared gateway on loopback, on P11's own port,
with its own ledger, and starts its budget at what that ledger already holds, so `--cap` limits the running total
across restarts. The consumer's declared tools pass through; provider-side tools are stripped as always.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from factory.gateway import Budget, GatewayPolicy, GatewayServer, Upstream
from factory.ledger import Ledger
from factory.netsvc import RunRegistry
from p10.gateway_session import KEY_ENV, LOOPBACK, UPSTREAM, take_lock
from p11 import budget
from p11.state import RUN

CELL = "p11-host"


def build(cap_usd: float, port: int, ledger_file: Path) -> tuple[GatewayServer, float]:
    if cap_usd > budget.HARD_CAP_USD:
        raise ValueError(f"cap {cap_usd} is above P11's hard cap of {budget.HARD_CAP_USD}")
    spent = budget.spend().total()
    registry = RunRegistry()
    registry.register(RUN, CELL, f"{LOOPBACK}/32")
    run_budget = Budget(cap_usd)
    run_budget.spent_usd = spent
    server = GatewayServer((LOOPBACK, port), ledger=Ledger(ledger_file), registry=registry,
                           upstream=Upstream(UPSTREAM), policy=GatewayPolicy(), budget=run_budget)
    return server, spent


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--cap", type=float, required=True, help="cap in USD on the ledger's running total")
    parser.add_argument("--port", type=int, default=budget.GATEWAY_PORT)
    parser.add_argument("--dry-run", action="store_true", help="say what would start and exit")
    args = parser.parse_args(argv)
    path = budget.gateway_ledger()
    spent = budget.spend().total()
    print(f"gateway for run {RUN!r} on {LOOPBACK}:{args.port}; ledger {path}; spent so far ${spent:.4f}; "
          f"cap ${args.cap:.2f}; upstream {UPSTREAM}")
    if args.cap > budget.HARD_CAP_USD:
        print(f"refused: the cap may not exceed ${budget.HARD_CAP_USD:.0f}")
        return 2
    if args.dry_run:
        print("dry run: nothing started.")
        return 0
    if not os.environ.get(KEY_ENV):
        print(f"{KEY_ENV} is not set in this shell. Export it here, and only here.")
        return 2
    lock = path.with_suffix(".lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    if not take_lock(lock):
        print(f"another gateway session holds {lock}")
        return 2
    try:
        server, _ = build(args.cap, args.port, path)
        print("serving; stop with Ctrl-C")
        server.serve_forever()
    except KeyboardInterrupt:
        print("stopped")
    finally:
        lock.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
