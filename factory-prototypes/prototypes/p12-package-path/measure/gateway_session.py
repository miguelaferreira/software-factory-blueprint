"""The gateway session for P12 (operator step; 0146 points 4 and 8). `scripts/start_gateway.sh` starts it.

This is the only P12 process that holds the provider key. It runs the shared gateway on loopback, on P12's own port and
ledger, and starts its budget at what that ledger holds, so `--cap` limits the running total across restarts. The control
plane's gateway uses it as its upstream, so agent cells and host-side reviews meet at one meter.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import budget

from factory.gateway import Budget, GatewayPolicy, GatewayServer, Upstream
from factory.ledger import Ledger
from factory.netsvc import RunRegistry
from p10.gateway_session import KEY_ENV, LOOPBACK, UPSTREAM, take_lock

CELL = "p12-host"


def build(cap_usd: float, port: int, ledger_file: Path) -> GatewayServer:
    if cap_usd > budget.HARD_CAP_USD:
        raise ValueError(f"cap {cap_usd} is above P12's hard cap of {budget.HARD_CAP_USD}")
    registry = RunRegistry()
    registry.register(budget.RUN, CELL, f"{LOOPBACK}/32")
    run_budget = Budget(cap_usd)
    run_budget.spent_usd = budget.spend().total()
    return GatewayServer((LOOPBACK, port), ledger=Ledger(ledger_file), registry=registry, upstream=Upstream(UPSTREAM), policy=GatewayPolicy(), budget=run_budget)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--cap", type=float, required=True, help="cap in USD on the ledger's running total")
    parser.add_argument("--port", type=int, default=budget.GATEWAY_PORT)
    parser.add_argument("--dry-run", action="store_true", help="say what would start and exit")
    args = parser.parse_args(argv)
    path, spent = budget.ledger(), budget.spend().total()
    print(f"gateway for run {budget.RUN!r} on {LOOPBACK}:{args.port}; ledger {path}; spent so far ${spent:.4f}; cap ${args.cap:.2f}; upstream {UPSTREAM}")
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
        server = build(args.cap, args.port, path)
        print("serving; stop with Ctrl-C")
        server.serve_forever()
    except KeyboardInterrupt:
        print("stopped")
    finally:
        lock.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
