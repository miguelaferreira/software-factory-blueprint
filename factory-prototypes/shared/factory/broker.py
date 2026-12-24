"""Resource broker (Z1), P1 scope.

P1 only needs the broker's edge: it is the cell's single sanctioned path to
remote content, it answers typed requests from a fixed catalog or refuses
with a stable code, and it stands in for the package mirror and git proxy
(empty in P1, so every package and clone is refused and logged). The fetch,
scan and transform stages belong to later prototypes.

It also receives the in-cell egress guard's reports (cell-ready and
egress-blocked), which it writes to the ledger labelled with their source.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol

from factory import events as ev
from factory.ledger import Ledger
from factory.netsvc import FactoryHandler, FactoryHTTPServer, RunBinding, RunRegistry

# The in-cell guard tags a blocked packet that the test user sent with this value (0021, 0024).
RUNNER_TEST = "test"

# Request kinds from the P1 deep dive, and which roles may use them.
PACKAGE = "package"
KIND_ROLES = {
    PACKAGE: {"builder", "judge"},
    "versioned-docs": {"builder", "judge", "scout"},
    "catalog-url": {"builder", "judge", "scout"},
    "registered-api": {"builder", "judge", "scout"},
    "source-archive": {"builder", "scout"},
    "web-search": {"scout"},
    "open-web-url": {"scout"},
}
CELL_EVENT_KINDS = {ev.KIND_CELL_READY, ev.KIND_EGRESS_BLOCKED, ev.KIND_HARNESS_VERIFIED, ev.KIND_HARNESS_MISMATCH,
                    ev.KIND_STUB_FINISHED}


@dataclass
class Catalog:
    """Vetted content the broker can serve. P1 ships one fixture document."""

    entries: dict[tuple[str, str], Path] = field(default_factory=dict)

    def lookup(self, kind: str, key: str) -> Path | None:
        return self.entries.get((kind, key))


class PackageAnswer(Protocol):
    status: int
    body: bytes
    content_type: str
    headers: dict[str, str]


class PackageRoute(Protocol):
    """What the broker asks about packages (0138, 0142, 0144). The policy is behind it, not here."""

    def is_build_peer(self, ip: str) -> bool:
        """The address belongs to a build cell's network."""
        ...

    def get(self, path: str, binding: RunBinding | None, from_build: bool) -> PackageAnswer | None:
        """The answer to a GET, or None when the path isn't a package route for this caller."""
        ...

    def request(self, body: dict, binding: RunBinding | None) -> tuple[int, dict]:
        """A typed package request from an agent's cell: (status, answer)."""
        ...


class BrokerServer(FactoryHTTPServer):
    def __init__(self, address, *, ledger: Ledger, registry: RunRegistry, catalog: Catalog, cell_tokens: dict[str, str],
                 test_runner: Callable[[RunBinding], tuple[int, dict]] | None = None,
                 test_window: Callable[[str], bool] | None = None, on_test_outside: Callable[[str], None] | None = None,
                 packages: PackageRoute | None = None):
        self.catalog = catalog
        # 0138: answers the two package prefixes, and a build cell's. Without one every package is refused.
        self.packages = packages
        # 0032: whether a run is inside a test run (a test-runner report outside one is the guard's, and counts),
        # and what to do when one is not.
        self.test_window = test_window
        self.on_test_outside = on_test_outside
        # 0024: runs the run's declared test command as the test user and says how it went.
        self.test_runner = test_runner
        # run id -> token the cell guard must present (kept out of the agent's env).
        self.cell_tokens = cell_tokens
        super().__init__(address, BrokerHandler, ledger=ledger, registry=registry, source=ev.SOURCE_BROKER)


    def verify_request(self, request, client_address) -> bool:
        """A build cell's network is known to the package route only, so no other service ever admits it (0144)."""
        return (self.packages is not None and self.packages.is_build_peer(client_address[0])) \
            or super().verify_request(request, client_address)


class BrokerHandler(FactoryHandler):
    server: BrokerServer

    def _from_build(self) -> bool:
        packages = self.server.packages
        return packages is not None and packages.is_build_peer(self.client_address[0])

    def _json(self, status: int, payload: dict):
        self.send_bytes(status, json.dumps(payload).encode())

    def _refuse(self, kind: str, code: str, **data):
        self.record(kind, refusal=code, **data)
        self._json(404 if code == ev.REFUSAL_NOT_IN_CATALOG else 403, {"refusal": code})

    def do_GET(self):
        path = self.path.split("?")[0]
        answer = self.server.packages.get(path, self.binding, self._from_build()) if self.server.packages else None
        if answer is not None:
            return self.send_bytes(answer.status, answer.body, answer.content_type, answer.headers)
        if self._from_build():
            return self._refuse(ev.KIND_BROKER_REFUSAL, ev.REFUSAL_BAD_REQUEST, path=path, method="GET")
        for prefix, kind in (
            (ev.BROKER_PREFIX_NPM, ev.KIND_PACKAGE_REFUSED),
            (ev.BROKER_PREFIX_PYPI, ev.KIND_PACKAGE_REFUSED),
            (ev.BROKER_PREFIX_GIT, ev.KIND_GIT_REFUSED),
        ):
            if path.startswith(prefix):
                return self._refuse(kind, ev.REFUSAL_NOT_IN_CATALOG, path=path)
        self._refuse(ev.KIND_BROKER_REFUSAL, ev.REFUSAL_BAD_REQUEST, path=path, method="GET")

    def do_POST(self):
        path = self.path.split("?")[0]
        raw = self.read_body()
        if self._from_build():
            return self._refuse(ev.KIND_BROKER_REFUSAL, ev.REFUSAL_BAD_REQUEST, path=path)
        if path.startswith(ev.BROKER_PREFIX_GIT):
            return self._refuse(ev.KIND_GIT_REFUSED, ev.REFUSAL_NOT_IN_CATALOG, path=path)
        try:
            body = json.loads(raw or b"{}")
        except ValueError:  # not JSON, or not even text: a package manager compresses its audit call (0152)
            body = None
        if not isinstance(body, dict):
            kind = ev.KIND_PACKAGE_REFUSED if path.startswith((ev.BROKER_PREFIX_NPM, ev.BROKER_PREFIX_PYPI)) else ev.KIND_BROKER_REFUSAL
            return self._refuse(kind, ev.REFUSAL_BAD_REQUEST, path=path)
        if path == ev.BROKER_PATH_CELL_EVENTS:
            return self._cell_event(body)
        if path == ev.BROKER_PATH_TEST_RUNS:
            return self._test_run()
        if path == ev.BROKER_PATH_REQUESTS:
            return self._typed_request(body)
        self._refuse(ev.KIND_BROKER_REFUSAL, ev.REFUSAL_BAD_REQUEST, path=path)

    def _typed_request(self, body: dict):
        kind, role, key = body.get("kind", ""), body.get("role", "builder"), body.get("key", "")
        if role not in KIND_ROLES.get(kind, set()):
            return self._refuse(ev.KIND_BROKER_REFUSAL, ev.REFUSAL_KIND_NOT_ALLOWED, request_kind=kind, role=role, key=key)
        if kind == PACKAGE and self.server.packages is not None:
            status, payload = self.server.packages.request(body, self.binding)
            return self._json(status, payload)
        source = self.server.catalog.lookup(kind, key)
        if source is None:
            return self._refuse(ev.KIND_BROKER_REFUSAL, ev.REFUSAL_NOT_IN_CATALOG, request_kind=kind, key=key)
        content = source.read_text()
        digest = hashlib.sha256(content.encode()).hexdigest()
        label = {"source": f"{kind}:{key}", "sha256": digest, "trust": "vetted-fixture", "taint": "vetted-remote"}
        self.record(ev.KIND_BROKER_REQUEST_SERVED, request_kind=kind, key=key, sha256=digest)
        self._json(200, {"handle": f"sha256:{digest}", "label": label, "content": content})

    def _test_run(self):
        """0024: the request has no parameters. Which command runs, as whom and where is Z1's
        configuration; the agent only decides when."""
        binding = self.binding
        if binding is None or self.server.test_runner is None:
            self.record(ev.KIND_TEST_RUN_REFUSED, refusal=ev.REFUSAL_NOT_IN_CATALOG)
            return self._json(404, {"refusal": ev.REFUSAL_NOT_IN_CATALOG})
        status, payload = self.server.test_runner(binding)
        self._json(status, payload)

    def _cell_event(self, body: dict):
        binding = self.binding
        token = self.headers.get(ev.HEADER_CELL_TOKEN, "")
        expected = self.server.cell_tokens.get(binding.run) if binding else None
        kind = body.pop("kind", "")
        if kind not in CELL_EVENT_KINDS:
            return self._json(400, {"refusal": ev.REFUSAL_BAD_REQUEST})
        authentic = bool(expected) and token == expected
        run = binding.run if binding else "unregistered"
        cell = binding.cell if binding else ""
        # Only the guard, which holds the cell token, may say a packet came from the test user.
        # A claim without the token is recorded as the agent's own and counts (0021).
        runner = body.pop("runner", "")
        source = ev.SOURCE_TEST_RUNNER if authentic and runner == RUNNER_TEST else ev.SOURCE_CELL_GUARD
        if runner and not (authentic and runner == RUNNER_TEST):
            body["claimed_runner"] = runner
        outside = source == ev.SOURCE_TEST_RUNNER and self.server.test_window is not None \
            and not self.server.test_window(run)
        if outside:  # 0032: a packet of the test user with no test run on is not the test runner's
            source = ev.SOURCE_CELL_GUARD
            body["outside_test_window"] = True
        self.server.ledger.append(run=run, cell=cell, source=source, kind=kind, authentic=authentic, **body)
        if outside and self.server.on_test_outside:
            self.server.on_test_outside(run)
        self._json(200, {"ok": True})
