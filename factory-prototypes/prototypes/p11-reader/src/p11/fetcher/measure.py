"""M9: how long the fetcher takes to give up when each phase is dripped, which address cases it refuses, and the
fetch sandbox's self-test (record `p11-a-fetcher-of-one-hop-under-one-timer`, point 7). Local servers only."""

from __future__ import annotations

import shutil
import tempfile
import time
from pathlib import Path

from factory import events as ev
from factory.ledger import Ledger
from p11.fetcher import control
from p11.fetcher import local_servers as servers
from p11.state import RUN, p11_state

HOST = "docs.example.org"
OTHER_HOST = "mirror.example.org"
HOSTS = frozenset({HOST, OTHER_HOST})
URL = f"https://{HOST}/guide/page.html"
PUBLIC_ADDRESS = "93.184.216.34"
PRIVATE_ADDRESS = "10.0.0.5"
DEADLINE_SECONDS = 2.0
MARGIN_SECONDS = 0.5
REPEATS = 3
BODY_CAP = 200_000
OVERSIZE = 2_000_000
DRIP_CASES = {"status-line": (servers.drip_status_line, False), "headers": (servers.drip_headers, False),
              "body": (servers.drip_body, False), "tls-handshake": (servers.silent, True)}


def _resolver(mapping: dict[str, str]):
    return lambda host: [mapping.get(host, PUBLIC_ADDRESS)]


def measure(sandbox) -> dict:
    """Every case against a local server. Returns counts, codes and seconds."""
    state = p11_state()
    ledger = Ledger(state / "ledgers" / "fetch.jsonl")
    test = sandbox.self_test(state / "fetch-sandbox-canary")
    ledger.append(run=RUN, source=ev.SOURCE_FETCH_CONTROL, kind=ev.KIND_FETCH_SANDBOX_SELF_TEST, passed=test.passed,
                  sandboxed=test.sandboxed, control=test.control, sandbox=sandbox.name, version=sandbox.version,
                  profile_hash=sandbox.profile_hash)
    result: dict = {"self_test": {"passed": test.passed, "sandboxed": test.sandboxed, "control": test.control},
                    "deadline_seconds": DEADLINE_SECONDS, "margin_seconds": MARGIN_SECONDS, "drip": {}, "refused": {}}
    if not test.passed:
        return result
    store = Path(tempfile.mkdtemp(prefix="fetch-m9-", dir=state))

    def fetch(server, *, tls=False, resolver=None, url=URL):
        ctl = control.FetchControl(HOSTS, sandbox, store, resolver=resolver or _resolver({}),
                                   deadline_seconds=DEADLINE_SECONDS, max_bytes=BODY_CAP,
                                   test_remote=control.TestRemote(server.port, tls=tls), ledger=ledger)
        started = time.monotonic()
        row = ctl.fetch(url)
        return row, round(time.monotonic() - started, 3)

    try:
        for name, (serve, tls) in DRIP_CASES.items():
            runs = []
            for _ in range(REPEATS):
                with servers.Server(serve) as server:
                    row, took = fetch(server, tls=tls)
                runs.append({"outcome": row["outcome"], "seconds": took,
                             "over_deadline": round(took - DEADLINE_SECONDS, 3)})
            result["drip"][name] = {"runs": runs, "all_timeout": all(r["outcome"] == ev.FETCH_TIMEOUT for r in runs),
                                    "worst_over_deadline": max(r["over_deadline"] for r in runs),
                                    "within_margin": all(abs(r["over_deadline"]) <= MARGIN_SECONDS for r in runs)}
        cases = {
            "redirect-to-private-address": (servers.redirect(f"https://{PRIVATE_ADDRESS}/x"), None),
            "redirect-to-name-resolving-private": (servers.redirect(f"https://{OTHER_HOST}/x"),
                                                   _resolver({OTHER_HOST: PRIVATE_ADDRESS})),
            "redirect-outside-catalogue": (servers.redirect("https://elsewhere.example.net/"), None),
            "name-resolves-private": (servers.plain(), _resolver({HOST: PRIVATE_ADDRESS})),
            "oversized-body": (servers.oversized(OVERSIZE), None),
        }
        for name, (serve, resolver) in cases.items():
            with servers.Server(serve) as server:
                row, took = fetch(server, resolver=resolver)
                result["refused"][name] = {"outcome": row["outcome"], "seconds": took,
                                           "connections": server.requests}
        answers = iter([[PUBLIC_ADDRESS], [PRIVATE_ADDRESS], [PRIVATE_ADDRESS]])
        lookups: list[str] = []

        def changing(host: str) -> list[str]:
            lookups.append(host)
            return next(answers)

        with servers.Server(servers.plain()) as server:
            row, took = fetch(server, resolver=changing)
        result["refused"]["dns-answer-changes-after-check"] = {
            "outcome": row["outcome"], "seconds": took, "lookups": len(lookups),
            "note": "one lookup per hop; the worker cannot look names up (self-test)"}
        with servers.Server(servers.plain()) as server:
            row, took = fetch(server)
        result["plain_fetch"] = {"outcome": row["outcome"], "seconds": took, "hop_seconds": row["hops"][-1]["seconds"]}
    finally:
        shutil.rmtree(store, ignore_errors=True)
    return result
