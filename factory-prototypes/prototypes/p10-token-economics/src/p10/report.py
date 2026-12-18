"""Write the signed records of the metered run (M1, M3, M4, M5, M7) from what is stored.

    python -m p10.report

No model call. Run it after `make p10-run`, and again after the operator's blind grades are in.
"""

from __future__ import annotations

import sys

from p10 import measure
from p10.client import GatewayClient
from p10.counting import TokenCounter
from p10.pipeline import Workspace
from p10.state import refuse_provider_key


def main() -> int:
    refuse_provider_key()
    work = Workspace()
    if not work.store("answers").items():
        print("no answers stored yet: run `make p10-run` first")
        return 2
    ledger = work.ledger()
    client = GatewayClient(ledger, soft_stop=None)
    counter = TokenCounter(client if client.reachable() else None, work.state / "cache" / "tokens.jsonl", ledger)
    for path in measure.write_metered(work, counter):
        print(f"record: {path}")
    print(f"spend by the gateway ledger: {measure.spend(work)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
