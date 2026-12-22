"""Puts a mirror together for a session, a suite or a measurement (Z1). State is in `.factory/p12/`, outside git."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from adapters.environment.interface import EnvironmentBuilder
from adapters.registry.npm.adapter import NpmRegistry
from adapters.registry.pypi.adapter import PypiRegistry
from adapters.sandbox.interface import SandboxRuntime
from factory import events as ev
from factory.ledger import Ledger
from p12.catalogue import Catalogue
from p12.edge import MirrorEdge
from p12.mirror import NO_LIMIT, Asker, Mirror
from p12.route import FLOW_NONE, Packages
from p12.rules import Rules
from p12.upstream import Cached, Upstream, live

ROOT = Path(__file__).resolve().parents[4]
STATE = ROOT / ".factory" / "p12"
REPORTED = STATE / "reported.jsonl"  # the feed's malware reports, made by `python -m p12.feed`
DOCUMENT_TTL = 3600.0
OPERATOR = Asker("operator-locks", NO_LIMIT)
Lock = tuple[EnvironmentBuilder, str]


def formats() -> list:
    return [NpmRegistry(), PypiRegistry()]


def live_upstream(state: Path = STATE) -> Upstream:
    """The three registry hosts, through P11's sandboxed fetcher, behind a cache on disk."""
    from adapters.fetch_sandbox.macos_sandbox_exec.adapter import MacosFetchSandbox
    hosts = frozenset().union(*(f.hosts for f in formats()))
    return Cached(live(state / "fetch", MacosFetchSandbox(), hosts), state / "cache", DOCUMENT_TTL)


def names_of(locks: list[Lock]) -> dict[str, frozenset[str]]:
    """The names a suite's own locks hold: all it needs of the name lists, so it doesn't depend on the full ones."""
    found: dict[str, set[str]] = {f.ecosystem: set() for f in formats()}
    for builder, text in locks:
        found[builder.registry] |= {e.name for e in builder.entries(text)}
    return {k: frozenset(v) for k, v in found.items()}


def for_locks(locks: list[Lock], log, upstream: Upstream | None = None, rules: Rules | None = None, flow: str = FLOW_NONE) -> Packages:
    """A mirror for a session whose packages are known before it starts."""
    mirror = Mirror(formats(), upstream or live_upstream(), Catalogue(log=log), names_of(locks), rules=rules or Rules.load(), log=log)
    return Packages(mirror, flow)


def ledger_log(ledger: Ledger):
    return lambda kind, run="mirror", **data: ledger.append(run=run, source=ev.SOURCE_MIRROR, kind=kind, **data)


@contextmanager
def serving(runtime: SandboxRuntime, relay_image: str, locks: list[Lock], state: Path, port: int) -> Iterator[MirrorEdge]:
    """An edge for a script that builds environments with no control plane of its own."""
    from factory.broker import BrokerServer, Catalog
    from factory.netsvc import RunRegistry, start_in_thread
    ledger = Ledger(state / "mirror.jsonl")
    packages = for_locks(locks, ledger_log(ledger))
    server = BrokerServer(("0.0.0.0", port), ledger=ledger, registry=RunRegistry(), catalog=Catalog(), cell_tokens={}, packages=packages)
    start_in_thread(server)
    try:
        yield MirrorEdge(runtime, packages, port, relay_image)
    finally:
        server.shutdown()
        server.server_close()
