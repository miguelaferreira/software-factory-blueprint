"""Write the signed records of the metered run (M1, M3, M4, M5, M7, hidden-question rules) from what is stored.

    python -m p10.report          # all six records
    python -m p10.report m7       # M7 alone, after the operator's blind grades are in
    python -m p10.report m5       # M5 alone, after a change to how the carried cost is priced
    python -m p10.report checks   # the bias-checks record again, from what review round 1 stored
    python -m p10.report aria     # the aria-hidden check's record again, from what review round 2 stored

No model call. Run it after `make p10-run`.
"""

from __future__ import annotations

import sys

from p10 import measure
from p10.client import GatewayClient
from p10.counting import TokenCounter
from p10.pipeline import Workspace
from p10.state import refuse_provider_key


ONLY_M7 = "m7"
ONLY_M5 = "m5"
ONLY_CHECKS = "checks"
ONLY_ARIA = "aria"


def main(argv: list[str] | None = None) -> int:
    refuse_provider_key()
    argv = sys.argv[1:] if argv is None else argv
    work = Workspace()
    if not work.store("answers").items():
        print("no answers stored yet: run `make p10-run` first")
        return 2
    if argv[:1] == [ONLY_M7]:
        print(f"record: {measure.write_m7(work)}")
        return 0
    if argv[:1] == [ONLY_M5]:
        print(f"record: {measure.write_m5(work)}")
        return 0
    if argv[:1] == [ONLY_CHECKS]:
        record = measure.sign_and_write(measure.RECORD_BIAS_CHECKS, work, measure.bias_checks(work),
                                        measure.ledgers_of(work))
        print(f"record: {record}")
        return 0
    ledger = work.ledger()
    client = GatewayClient(ledger, soft_stop=None)
    counter = TokenCounter(client if client.reachable() else None, work.state / "cache" / "tokens.jsonl", ledger)
    if argv[:1] == [ONLY_ARIA]:
        record = measure.sign_and_write(measure.RECORD_ARIA, work, measure.aria_check(work, counter),
                                        measure.ledgers_of(work))
        print(f"record: {record}")
        return 0
    for path in measure.write_metered(work, counter):
        print(f"record: {path}")
    print(f"spend by the gateway ledger: {measure.spend(work)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
