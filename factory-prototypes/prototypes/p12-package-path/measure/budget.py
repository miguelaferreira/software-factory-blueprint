"""P12's caps (0146). The meter is the ledger of P12's own gateway session, read with P10's `LedgerSpend`."""

from __future__ import annotations

from pathlib import Path

from common import service

from p10 import budget as p10_budget

RUN = "p12"
HARD_CAP_USD, PILOT_CAP_USD = 10.0, 1.0
RUN_MARGIN_USD = 0.40  # no agent run starts with less than this left: the dearest run so far is checked against it
GATEWAY_PORT = 8742
GATEWAY_URL = f"http://127.0.0.1:{GATEWAY_PORT}"


def ledger() -> Path:
    return service.STATE / "ledgers" / "gateway.jsonl"


def spend() -> p10_budget.LedgerSpend:
    return p10_budget.LedgerSpend(ledger(), RUN)


def soft_stop(cap_usd: float) -> p10_budget.SoftStop:
    if cap_usd > HARD_CAP_USD:
        raise ValueError(f"cap {cap_usd} is above P12's hard cap of {HARD_CAP_USD}")
    return p10_budget.SoftStop(spend(), cap_usd, RUN_MARGIN_USD)
