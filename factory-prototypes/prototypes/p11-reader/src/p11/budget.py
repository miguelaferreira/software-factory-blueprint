"""P11's caps (record `p11-metered-calls-through-its-own-gateway-session`). The meter is the gateway's ledger, read
with P10's `LedgerSpend`."""

from __future__ import annotations

from pathlib import Path

from p10 import budget as p10_budget
from p11.state import RUN, p11_state

HARD_CAP_USD = 35.0
PILOT_CAP_USD = 3.0
PER_CALL_CEILING_USD = p10_budget.PER_CALL_CEILING_USD
MAX_IN_FLIGHT = 4
PILOT_IN_FLIGHT = 2
GATEWAY_PORT = 8741
GATEWAY_URL = f"http://127.0.0.1:{GATEWAY_PORT}"


def gateway_ledger() -> Path:
    return p11_state() / "ledgers" / "gateway.jsonl"


def spend() -> p10_budget.LedgerSpend:
    return p10_budget.LedgerSpend(gateway_ledger(), RUN)


def soft_stop(cap_usd: float, in_flight: int) -> p10_budget.SoftStop:
    if cap_usd > HARD_CAP_USD:
        raise ValueError(f"cap {cap_usd} is above P11's hard cap of {HARD_CAP_USD}")
    return p10_budget.SoftStop(spend(), cap_usd, p10_budget.soft_margin(in_flight))
