"""The gateway session for P10 (operator step; record `p10-metered-calls-from-a-host-process`).

    ANTHROPIC_API_KEY=... python -m p10.gateway_session --cap 3      # the pilot
    ANTHROPIC_API_KEY=... python -m p10.gateway_session --cap 35     # the full run

This is the only P10 process that holds the provider key. It runs the shared gateway on loopback with an empty tool
policy, writes its own ledger, and starts its budget at what that ledger already holds, so `--cap` limits the running
total across restarts.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from factory.gateway import Budget, GatewayPolicy, GatewayServer, Upstream
from factory.ledger import Ledger
from factory.netsvc import RunRegistry
from p10 import budget
from p10.state import p10_state

UPSTREAM = "https://api.anthropic.com"
KEY_ENV = "ANTHROPIC_API_KEY"
DEFAULT_PORT = 8740
CELL = "p10-host"
LOOPBACK = "127.0.0.1"


def ledger_path() -> Path:
    return p10_state() / "ledgers" / "gateway.jsonl"


def take_lock(path: Path) -> bool:
    """One gateway per ledger: a hash chain has one writer."""
    if path.exists():
        try:
            pid = int(path.read_text().strip() or 0)
            os.kill(pid, 0)
            return False
        except (ValueError, ProcessLookupError):
            pass
        except PermissionError:
            return False
    path.write_text(str(os.getpid()))
    return True


def build(cap_usd: float, port: int, ledger_file: Path) -> tuple[GatewayServer, float]:
    if cap_usd > budget.HARD_CAP_USD:
        raise ValueError(f"cap {cap_usd} is above P10's hard cap of {budget.HARD_CAP_USD}")
    spent = budget.LedgerSpend(ledger_file).total()
    ledger = Ledger(ledger_file)
    registry = RunRegistry()
    registry.register(budget.RUN, CELL, f"{LOOPBACK}/32")
    run_budget = Budget(cap_usd)
    run_budget.spent_usd = spent
    server = GatewayServer((LOOPBACK, port), ledger=ledger, registry=registry, upstream=Upstream(UPSTREAM),
                           policy=GatewayPolicy(), budget=run_budget)
    return server, spent


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--cap", type=float, required=True, help="cap in USD on the ledger's running total")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--dry-run", action="store_true", help="say what would start and exit")
    args = parser.parse_args(argv)
    path = ledger_path()
    spent = budget.LedgerSpend(path).total()
    print(f"gateway for run {budget.RUN!r} on {LOOPBACK}:{args.port}; ledger {path}; spent so far ${spent:.4f}; "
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
