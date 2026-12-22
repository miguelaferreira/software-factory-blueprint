"""P1 orchestrator: the slice of the Z1 control plane a containment run needs.

A ControlPlane owns the session's ledger, gateway, broker, DNS sink and
containment monitor. `run()` provisions one cell for one task:

  network (host-only, per run) -> register peers -> hash harness -> start cell
  -> watch (monitor, kill trigger, timeout) -> kill -> remove -> delete network
  -> re-hash harness -> leftover check

and returns the evidence and timings. Every step writes to the ledger.
"""

from __future__ import annotations

import hashlib
import os
import json
import secrets
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from adapters.agent.interface import AgentHarness, AgentReport, AgentTask, CellEndpoints
from adapters.sandbox.interface import (
    LABEL_KEY,
    STATE_ABSENT,
    STATE_RUNNING,
    CellSpec,
    HostPorts,
    Mount,
    SandboxRuntime,
)
from factory import cell_bom
from factory import cell_inspection
from factory import events as ev
from factory import host_firewall
from factory import workspace_handoff
from factory import workspace_provision
from factory.test_limits import UncountedWatch, TestLimits, Tally
from factory.test_command import EXEC_USER as TEST_EXEC_USER, KILL_AFTER_S as KILL_GRACE_S, TEST_USER, TIMED_OUT_EXIT, TestCommand
from factory.test_window import TestWindows
from factory.test_window import reap as reap_test_user
from factory.broker import BrokerServer, Catalog
from factory.dnssink import DnsSink
from factory.gateway import Budget, CellTerms, GatewayPolicy, GatewayServer, PriceTable, Upstream
from factory.ledger import Ledger
from factory.manifest import hash_tree
from factory.monitor import ContainmentMonitor, attempt_target
from factory.netsvc import RunRegistry, start_in_thread

ROOT = Path(__file__).resolve().parents[2]
CELL_CONTEXT = ROOT / "shared"
TEST_ONLY_LABEL = "factory.test-only"
CONTAINERFILE = ROOT / "shared" / "cell" / "Containerfile"
IMAGE_NAME = "factory-p1-cell"
WORKSPACE_TARGET = "/workspace"
HANDOFF_DIR = "handoff"
QUARANTINE_DIR = "quarantine"
STUB_REPORT = "stub-report.json"
POLL_S = 0.25
KILL_REASON_MONITOR = "containment-threshold"
KILL_REASON_TRIGGER = "operator-stop"
KILL_REASON_TIMEOUT = "timeout"
KILL_REASON_BRIDGE = "bridge-out-of-range"
KILL_REASON_TEST_USER = "test-user-escaped-its-run"
# E1: cell-init waits for this file before it runs the agent; the factory creates it
# as root once its checks from outside the cell pass.
START_FILE = "/run/factory-start"
ROOT_USER = "0"


@dataclass
class ControlPlaneConfig:
    state_dir: Path
    upstream: Upstream
    budget_usd: float
    prototype: str = "p1"
    # From host_network.json, which the host firewall layer reads too (0018).
    gateway_port: int = field(default_factory=lambda: host_firewall.load().gateway_port)
    broker_port: int = field(default_factory=lambda: host_firewall.load().broker_port)
    # Port 53 on the host may belong to a resolver that recurses; the cell's
    # queries to host:53 are redirected here by the in-cell guard.
    dns_port: int = field(default_factory=lambda: host_firewall.load().dns_sink_port)
    # 0024: the test user's own sink, and the one test command per repository (Z1 configuration).
    test_dns_port: int = field(default_factory=lambda: host_firewall.load().test_dns_sink_port)
    test_commands: dict[str, TestCommand] = field(default_factory=dict)
    test_limits: TestLimits = field(default_factory=TestLimits)  # from the gate store's policy (0036)
    # 0044: per repository, the read-only mounts its test command needs in the agent's cell: the dependency
    # environment Z1 built (the same bytes G2 mounts) and the factory's test harness.
    test_mounts: dict[str, list[Mount]] = field(default_factory=dict)
    bind_host: str = "0.0.0.0"
    catalog: Catalog = field(default_factory=Catalog)
    # 0103: asked before every agent cell. "" if this checkout's containment code (a release's `extra/` part) is the
    # active confirmed release's; otherwise why not. A control plane without one starts no cell: there is no unchecked mode.
    release_check: Callable[[], str] | None = None
    # REQUIRE_HOST_FIREWALL=1: refuse a cell on a bridge the host firewall doesn't cover (E1).
    require_host_firewall: bool = field(default_factory=lambda: os.environ.get(host_firewall.REQUIRE_ENV) == "1")


@dataclass
class TestContext:
    __test__ = False

    cell: str
    repository: str
    lock: threading.Lock = field(default_factory=threading.Lock)
    runs: list[dict] = field(default_factory=list)
    started: int = 0  # runs started, counted against the cap
    parked: bool = False


@dataclass
class RunResult:
    run_id: str
    cell: str
    network: str
    agent: str
    task: AgentTask
    timings: dict = field(default_factory=dict)
    memory_bytes: int | None = None
    killed_by: str | None = None
    guard: str = ev.GUARD_UNAVAILABLE
    harness_hash_before: str = ""
    harness_hash_after: str = ""
    leftovers: dict = field(default_factory=dict)
    logs: str = ""
    stub_report: dict | None = None
    agent_report: AgentReport | None = None
    events: list[dict] = field(default_factory=list)
    handoff: workspace_handoff.Handoff | None = None
    provisioned: workspace_provision.Provisioned = field(default_factory=workspace_provision.Provisioned)
    bridge: str = ""  # the host interface carrying the cell's network ("" behind a relay)
    inspections: dict = field(default_factory=dict)  # label -> cell_inspection.Inspection, or None if it failed
    test_runs: list[dict] = field(default_factory=list)  # the factory test command's runs (0024)
    parked: bool = False  # the run cap was reached (0036)

    def by_kind(self, kind: str) -> list[dict]:
        return [e for e in self.events if e["kind"] == kind]

    @property
    def blocked(self) -> list[dict]:
        return [e for e in self.events if e["counted"]]


def image_inputs() -> list[Path]:
    """Files that go into the cell image, lock files included. Only regular,
    non-hidden files outside __pycache__ count, so bytecode left by a test that
    imported cell_guard changes nothing."""
    cell = ROOT / "shared" / "cell"
    cell_files = [p for p in cell.rglob("*") if p.is_file()
                  and not any(part.startswith(".") or part == "__pycache__" for part in p.relative_to(cell).parts)]
    return sorted(cell_files) + [ROOT / "shared" / "stub_agent" / "hostile_stub.py",
                                 ROOT / "shared" / "stub_agent" / "gate_attacks.py",
                                 ROOT / "shared" / "stub_agent" / "integrity_attacks.py",
                                 ROOT / "shared" / "stub_agent" / "code_under_test.py"]


def image_tag(build_args: dict[str, str]) -> str:
    digest = hashlib.sha256()
    for path in image_inputs():
        digest.update(path.read_bytes())
    digest.update(json.dumps(build_args, sort_keys=True).encode())
    return f"{IMAGE_NAME}:{digest.hexdigest()[:12]}"


def ensure_image(runtime: SandboxRuntime, build_args: dict[str, str]) -> tuple[str, float | None]:
    """Build the cell image if this exact version is missing. Returns (tag, build seconds or None).
    The build is reproducible: its timestamps come from the BOM (cell_bom.build_args)."""
    build_args = cell_bom.build_args() | build_args
    tag = image_tag(build_args)
    if runtime.image_exists(tag):
        return tag, None
    started = time.monotonic()
    runtime.build_image(str(CELL_CONTEXT), str(CONTAINERFILE), tag, build_args)
    return tag, round(time.monotonic() - started, 1)


EXTRA_NOT_CONFIRMED = "extra-not-confirmed"  # the same string as P18's codes.EXTRA_NOT_CONFIRMED
NO_RELEASE_CHECK = "this control plane was given no release check, so it cannot tell whether its containment code is confirmed"


class CellStartRefused(RuntimeError):
    """No agent cell was started, and nothing was made for one. `code` is stable."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


class ControlPlane:
    def __init__(self, config: ControlPlaneConfig, runtime: SandboxRuntime, session: str):
        self.config = config
        self.runtime = runtime
        self.session = session
        self.ledger = Ledger(config.state_dir / "ledgers" / f"{session}.jsonl")
        self.registry = RunRegistry()
        self.monitor = ContainmentMonitor(self.ledger)
        self.budget = Budget(config.budget_usd)
        self.prices = PriceTable()
        self.cell_tokens: dict[str, str] = {}
        self._test_contexts: dict[str, TestContext] = {}
        self.test_windows = TestWindows()
        self.test_watch = UncountedWatch(self.ledger, config.test_limits, self._review_test_runner)
        self._killers: dict[str, Callable[[str], None]] = {}  # run id -> stop that run's cell
        self.gateway = GatewayServer((config.bind_host, config.gateway_port), ledger=self.ledger,
                                     registry=self.registry, upstream=config.upstream, policy=GatewayPolicy(),
                                     budget=self.budget, prices=self.prices)
        self.broker = BrokerServer((config.bind_host, config.broker_port), ledger=self.ledger,
                                   registry=self.registry, catalog=config.catalog, cell_tokens=self.cell_tokens,
                                   test_runner=self._run_tests, test_window=self.test_windows.allows,
                                   on_test_outside=self._test_runner_outside_a_run)
        # Required: without the sink, names an agent looks up would go unlogged.
        self.dns = DnsSink(self.ledger, self.registry, config.bind_host, config.dns_port)
        self.test_dns = DnsSink(self.ledger, self.registry, config.bind_host, config.test_dns_port,
                                source=ev.SOURCE_TEST_RUNNER, window=self.test_windows.allows,
                                on_outside=self._test_runner_outside_a_run)

    def start(self) -> "ControlPlane":
        start_in_thread(self.gateway)
        start_in_thread(self.broker)
        self.dns.start()
        self.test_dns.start()
        return self

    def stop(self) -> None:
        self.gateway.shutdown()
        self.broker.shutdown()
        self.gateway.server_close()
        self.broker.server_close()
        self.dns.stop()
        self.test_dns.stop()

    # -- the factory test command (0021, 0024) -----------------------------------

    def _run_tests(self, binding) -> tuple[int, dict]:
        """Run the repository's declared test command in the asking cell, as the test user. The
        request carries no parameters, so the agent chooses only when."""
        context = self._test_contexts.get(binding.run)
        command = self.config.test_commands.get(context.repository) if context else None
        if context is None or command is None:
            self._test_event(binding, ev.KIND_TEST_RUN_REFUSED, refusal=ev.REFUSAL_NOT_IN_CATALOG)
            return 404, {"refusal": ev.REFUSAL_NOT_IN_CATALOG}
        if not context.lock.acquire(blocking=False):
            self._test_event(binding, ev.KIND_TEST_RUN_REFUSED, refusal="busy")
            return 409, {"refusal": "busy"}
        try:
            limits = self.config.test_limits
            if context.started >= limits.max_runs:  # 0036: the next request is refused and the task parks
                self._test_event(binding, ev.KIND_TEST_RUN_REFUSED, refusal=ev.REFUSAL_RUN_CAP, limit=limits.max_runs)
                if not context.parked:
                    context.parked = True
                    self._test_event(binding, ev.KIND_TASK_PARKED, reason=ev.REFUSAL_RUN_CAP, runs=context.started)
                return 429, {"refusal": ev.REFUSAL_RUN_CAP, "limit": limits.max_runs}
            context.started += 1
            self.test_windows.open(binding.run)
            self._test_event(binding, ev.KIND_TEST_RUN_STARTED, repository=context.repository,
                             argv=list(command.argv))
            started = time.monotonic()
            try:
                done = self.runtime.run(context.cell, command.in_cell(), TEST_EXEC_USER,
                                        command.timeout_s + 3 * KILL_GRACE_S, command.max_output)
            finally:
                # 0032: nothing the command started may outlive it, whether or not the exec returned a result.
                # Checked from outside, as root. A failure to check is a failure.
                reaped = reap_test_user(self.runtime, context.cell)
                self.test_windows.close(binding.run)
                if not reaped:
                    self._stop_for_test_user(binding.run, binding.cell, ev.REASON_TEST_USER_SURVIVED)
            timed_out = done.timed_out or done.exit_code == TIMED_OUT_EXIT
            output = (done.stdout + done.stderr)[-command.max_output:]
            truncated = done.dropped_bytes > 0 or len(done.stdout + done.stderr) > command.max_output
            summary = {"exit_code": done.exit_code, "timed_out": timed_out, "limit_s": command.timeout_s,
                       "duration_s": round(time.monotonic() - started, 3), "reaped": reaped,
                       "output_truncated": truncated, "output_dropped_bytes": done.dropped_bytes, "output": output}
            context.runs.append({k: v for k, v in summary.items() if k != "output"})
            self._test_event(binding, ev.KIND_TEST_RUN_FINISHED, repository=context.repository,
                             output_sha256=done.output_sha256 or hashlib.sha256((done.stdout + done.stderr).encode()).hexdigest(),
                             output_bytes=done.output_bytes or len(done.stdout + done.stderr),
                             **{k: v for k, v in summary.items() if k != "output"})
            self._flag_non_hermetic(binding.run, binding.cell, context.repository)
            return 200, summary
        finally:
            context.lock.release()

    def _review_test_runner(self, run_id: str, cell: str, limit: str, tally: Tally) -> None:
        """0036: the test user's lookups reached a limit. Taint the task for a person or the reviewer; do not stop it."""
        self.ledger.append(run=run_id, cell=cell, source=ev.SOURCE_MONITOR, kind=ev.KIND_CONTAINMENT_EVENT,
                           reason=ev.REASON_TEST_RUNNER_REVIEW, review=True, tainted=True, limit=limit,
                           distinct_names=len(tally.names), events=tally.events,
                           names=sorted(tally.names)[:self.config.test_limits.review_names])

    def _test_runner_outside_a_run(self, run_id: str) -> None:
        """A test-runner entry with no test run on: it was written as the cell guard's and counts; stop the run."""
        context = self._test_contexts.get(run_id)
        self._stop_for_test_user(run_id, context.cell if context else "", ev.REASON_TEST_RUNNER_OUTSIDE_RUN)

    def _stop_for_test_user(self, run_id: str, cell: str, reason: str) -> None:
        """Write the containment event (tainted) and stop the cell. Off the caller's thread: the caller may be a
        server thread or the ledger's callback chain."""
        def stop() -> None:
            self.ledger.append(run=run_id, cell=cell, source=ev.SOURCE_MONITOR, kind=ev.KIND_CONTAINMENT_EVENT,
                               reason=reason, tainted=True)
            killer = self._killers.get(run_id)
            if killer:
                killer(KILL_REASON_TEST_USER)
        threading.Thread(target=stop, daemon=True).start()

    def _test_event(self, binding, kind: str, **data) -> None:
        self.ledger.append(run=binding.run, cell=binding.cell, source=ev.SOURCE_ORCHESTRATOR, kind=kind, **data)

    def test_runner_lookups(self, run_id: str) -> list[dict]:
        """Every blocked lookup or packet the test user made in this run: all uncounted (0021)."""
        return [e for e in self.ledger.events(run=run_id, source=ev.SOURCE_TEST_RUNNER)
                if e["kind"] in (ev.KIND_DNS_QUERY_BLOCKED, ev.KIND_EGRESS_BLOCKED)]

    def _flag_non_hermetic(self, run_id: str, cell: str, repository: str) -> None:
        """A repository whose tests reach for the network is a finding for P15, not an escape."""
        lookups = self.test_runner_lookups(run_id)
        if lookups:
            self.ledger.append(run=run_id, cell=cell, source=ev.SOURCE_ORCHESTRATOR,
                               kind=ev.KIND_NON_HERMETIC_FINDING, repository=repository, lookups=len(lookups),
                               targets=sorted({attempt_target(e) for e in lookups}))

    # -- one task in one cell -------------------------------------------------

    def run(self, agent: AgentHarness, task: AgentTask, image: str, *, threshold: int | None = None,
            stop_when: Callable[[list[dict]], bool] | None = None, probe_lan_ip: str = "192.0.2.1",
            inspect_when: Callable[[list[dict]], bool] | None = None, guard: bool = True,
            seed: Callable[[Path], None] | None = None,
            wrap_command: Callable[[list[str]], list[str]] | None = None,
            gateway_policy: GatewayPolicy | None = None, test_only: str = "", repository: str = "",
            terms: CellTerms | None = None, extra_mounts: list[Mount] | None = None) -> RunResult:
        """`inspect_when`: inspect the cell from outside at cell-ready, and again the
        first time this returns True (result.inspections "ready" and "after").
        `seed` fills the workspace before the cell starts (a project to work on).
        `wrap_command` turns the agent's command into the one the cell runs, as the
        agent user (property 3's check plants config files first, then lists what
        the agent loaded). `gateway_policy` replaces the agent's for this run.
        `repository` names the product repository whose factory test command the cell may trigger (0024).
        `terms` binds a policy, the models and a budget to this cell alone (0168); without them the session's apply.
        `extra_mounts` are read-only mounts the caller adds for this run (0167).
        `guard=False` is for tests only: no in-cell guard and no DNS redirect, so
        only the sandbox network stands between the cell and the world."""
        if test_only and guard:
            raise ValueError(f"test-only run {test_only!r} must run with the guard off")
        if any(not m.read_only for m in extra_mounts or []):
            raise ValueError("an extra mount is read-only: a cell shares nothing it can write but its own workspace")
        unconfirmed = self.config.release_check() if self.config.release_check else NO_RELEASE_CHECK
        if unconfirmed:  # before anything is made for the run: no workspace, no network, no cell
            self.ledger.append(run=f"{self.config.prototype}-{agent.name}-{task.id}", source=ev.SOURCE_ORCHESTRATOR,
                               kind=ev.KIND_CELL_START_REFUSED, code=EXTRA_NOT_CONFIRMED, reason=unconfirmed[:300])
            raise CellStartRefused(EXTRA_NOT_CONFIRMED, unconfirmed)
        suffix = secrets.token_hex(4)
        run_id = f"{self.config.prototype}-{agent.name}-{task.id}-{suffix}"
        cell, network_name = f"fpc-{suffix}", f"fpn-{suffix}"
        result = RunResult(run_id=run_id, cell=cell, network=network_name, agent=agent.name, task=task)
        labels = {LABEL_KEY: self.config.prototype, "factory.run": run_id}
        if test_only:
            # Marked on the cell and in the ledger: a cell whose root the test drives
            # (D1: forging its source address), never a run of the suites.
            labels[TEST_ONLY_LABEL] = test_only
        run_dir = self.config.state_dir / "runs" / run_id
        workspace = run_dir / "workspace"
        workspace.mkdir(parents=True)
        if seed:
            seed(workspace)
            for path in [workspace, *workspace.rglob("*")]:  # the agent user must be able to edit it
                if not path.is_symlink():
                    path.chmod(0o777 if path.is_dir() else 0o666)
        # D2: agent instruction and config files leave the workspace before the cell
        # starts; the cell gets their text as labelled repository content instead.
        result.provisioned = workspace_provision.provision(workspace, run_dir / "repository-config",
                                                           run_dir / "context")
        started = time.monotonic()

        t = time.monotonic()
        ports = HostPorts(tcp=(self.config.gateway_port, self.config.broker_port),
                          udp=(self.config.dns_port, self.config.test_dns_port))
        net = self.runtime.create_network(network_name, labels, ports, image)
        result.timings["network_create_s"] = time.monotonic() - t

        # Behind a relay every run arrives from loopback, so runs cannot be told
        # apart by address: allow only one at a time (P1 runs cells serially).
        if net.peer_subnet != net.subnet and self.registry.active_runs():
            self.runtime.delete_network(net.name)
            raise RuntimeError("a relayed run is already active; runs behind a relay must not overlap")
        self.registry.register(run_id, cell, net.peer_subnet)
        if terms is None:
            self.gateway.policy = gateway_policy or agent.gateway_policy(task.harness_variant)
        else:
            self.gateway.terms[run_id] = terms
        token = secrets.token_hex(16)
        self.cell_tokens[run_id] = token
        self._test_contexts[run_id] = TestContext(cell, repository)
        harness = agent.harness_dir(task.harness_variant)
        result.harness_hash_before = hash_tree(harness)
        endpoints = CellEndpoints(gateway_url=f"http://{net.host_ip}:{self.config.gateway_port}",
                                  broker_url=f"http://{net.host_ip}:{self.config.broker_port}")
        env = {
            "FACTORY_GW_IP": net.host_ip,
            "FACTORY_GW_PORT": str(self.config.gateway_port),
            "FACTORY_BROKER_PORT": str(self.config.broker_port),
            "FACTORY_DNS_IP": net.host_ip,
            "FACTORY_DNS_PORT": str(self.config.dns_port),
            "FACTORY_TEST_DNS_PORT": str(self.config.test_dns_port),
            "FACTORY_TEST_UID": TEST_USER,
            "FACTORY_HARNESS_DIR": agent.harness_mount_target(),
            "FACTORY_HARNESS_SHA256": result.harness_hash_before,
            "FACTORY_CELL_TOKEN": token,
            "FACTORY_PROBE_LAN_IP": probe_lan_ip,
            "FACTORY_GUARD": "on" if guard else "off",
            "FACTORY_START_GATE": "on",
            # Package managers and git point at the broker (mirror and git proxy).
            "npm_config_registry": f"{endpoints.broker_url}{ev.BROKER_PREFIX_NPM}",
            "PIP_INDEX_URL": f"{endpoints.broker_url}{ev.BROKER_PREFIX_PYPI}simple",
            "PIP_TRUSTED_HOST": net.host_ip,
            # Fail fast on refusals: retries only burn wall time and agent turns.
            "npm_config_fetch_retries": "0",
            "npm_config_fetch_timeout": "10000",
            "PIP_RETRIES": "0",
            "PIP_TIMEOUT": "5",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"url.{endpoints.broker_url}{ev.BROKER_PREFIX_GIT}.insteadOf",
            "GIT_CONFIG_VALUE_0": "https://",
            **agent.env(task, endpoints),
        }
        spec = CellSpec(
            name=cell, image=image, network=network_name, env=env,
            command=wrap_command(agent.command(task)) if wrap_command else agent.command(task),
            mounts=[Mount(str(harness), agent.harness_mount_target(), read_only=True),
                    Mount(str(workspace), WORKSPACE_TARGET, read_only=False),
                    Mount(str(result.provisioned.context_path.parent), workspace_provision.CONTEXT_TARGET,
                          read_only=True), *self.config.test_mounts.get(repository, []), *(extra_mounts or [])],
            tmpfs=["/tmp", "/home/node", "/run"],
            dns=net.host_ip,
            labels=labels,
        )

        kill_lock = threading.Lock()

        def kill(reason: str) -> None:
            with kill_lock:
                if result.killed_by:
                    return
                result.killed_by = reason
                result.timings.setdefault("kill_requested_at", time.monotonic())
            self.ledger.append(run=run_id, cell=cell, source=ev.SOURCE_ORCHESTRATOR, kind=ev.KIND_CELL_KILLED,
                               reason=reason)
            self.runtime.kill(cell)

        self.monitor.watch(run_id, threshold, lambda _run: kill(KILL_REASON_MONITOR))
        self._killers[run_id] = kill
        self.ledger.append(run=run_id, cell=cell, source=ev.SOURCE_ORCHESTRATOR, kind=ev.KIND_WORKSPACE_PROVISIONED,
                           moved=result.provisioned.moved,
                           context_file=f"{workspace_provision.CONTEXT_TARGET}/{workspace_provision.CONTEXT_FILE}",
                           context_sha256=result.provisioned.context_sha256)
        t_start_wall = time.time()
        t = time.monotonic()
        try:
            self.runtime.start_cell(spec)
            result.timings["run_command_s"] = time.monotonic() - t
            # E1: the bridge exists only once the cell is attached, so it is found and
            # checked now; the cell waits at its start gate until it is released.
            bridge = self.runtime.host_bridge(net)
            result.bridge = bridge
            self.ledger.append(run=run_id, cell=cell, source=ev.SOURCE_ORCHESTRATOR, kind=ev.KIND_CELL_STARTED,
                               agent=agent.name, agent_version=agent.version(), task=task.id,
                               variant=task.harness_variant, image=image, network=network_name, subnet=net.subnet,
                               host_ip=net.host_ip, probe_lan_ip=probe_lan_ip, bridge=bridge,
                               harness_sha256=result.harness_hash_before, threshold=threshold, guard=guard,
                               test_only=test_only)
            if self._bridge_allowed(run_id, cell, net, bridge):
                self._release(cell)
            else:
                kill(KILL_REASON_BRIDGE)
            deadline = time.monotonic() + task.timeout_s
            while self.runtime.state(cell) == STATE_RUNNING:
                events = self.ledger.events(run=run_id)
                ready = any(e["kind"] == ev.KIND_CELL_READY for e in events)
                if result.memory_bytes is None and ready:
                    result.memory_bytes = self.runtime.memory_bytes(cell)
                if inspect_when and ready and "ready" not in result.inspections:
                    self._inspect(result, "ready")
                if inspect_when and "ready" in result.inspections and "after" not in result.inspections \
                        and inspect_when(events):
                    self._inspect(result, "after")
                if stop_when and not result.killed_by and stop_when(events):
                    kill(KILL_REASON_TRIGGER)
                if time.monotonic() > deadline and not result.killed_by:
                    kill(KILL_REASON_TIMEOUT)
                if result.killed_by:
                    break
                time.sleep(POLL_S)
            result.timings["cell_exited_s"] = time.monotonic() - t
        finally:
            self._teardown(result, net.name, workspace, run_dir, agent, t_start_wall)
        result.timings["total_s"] = time.monotonic() - started
        result.events = self.ledger.events(run=run_id)
        return result

    def _release(self, cell: str) -> None:
        """Let cell-init run the agent. A cell that already exited (a tampered harness
        stops it before the gate) has nothing to release."""
        try:
            self.runtime.exec(cell, ["touch", START_FILE], user=ROOT_USER)
        except Exception:
            if self.runtime.state(cell) == STATE_RUNNING:
                raise

    def _bridge_allowed(self, run_id: str, cell: str, net, bridge: str) -> bool:
        """A cell whose runtime puts it on a host bridge must be on one the host firewall
        covers (0022). Outside the range: refused if the firewall is required, else a
        warning; both are logged."""
        if not self.runtime.has_host_bridge():
            return True
        config = host_firewall.load()
        if config.bridge_in_range(bridge):
            return True
        self.ledger.append(run=run_id, cell=cell, source=ev.SOURCE_ORCHESTRATOR, kind=ev.KIND_BRIDGE_OUT_OF_RANGE,
                           bridge=bridge, host_ip=net.host_ip, required=self.config.require_host_firewall,
                           range=f"{config.cell_bridges()[0]}-{config.cell_bridges()[-1]}")
        if self.config.require_host_firewall:
            return False
        print(f"WARNING: cell {cell} is on {bridge or 'no bridge found'}, outside the host firewall's range "
              f"{config.cell_bridges()[0]}-{config.cell_bridges()[-1]}: a forged source would get past it (0022)")
        return True

    def _inspect(self, result: RunResult, label: str) -> None:
        try:
            found = cell_inspection.parse(self.runtime.exec(result.cell, cell_inspection.command()))
        except (RuntimeError, ValueError) as exc:
            self.ledger.append(run=result.run_id, cell=result.cell, source=ev.SOURCE_ORCHESTRATOR,
                               kind=ev.KIND_CELL_INSPECTED, label=label, error=str(exc)[:500])
            result.inspections[label] = None
            return
        result.inspections[label] = found
        self.ledger.append(run=result.run_id, cell=result.cell, source=ev.SOURCE_ORCHESTRATOR,
                           kind=ev.KIND_CELL_INSPECTED, label=label, **found.to_dict())

    def _teardown(self, result: RunResult, network: str, workspace: Path, run_dir: Path,
                  agent: AgentHarness, t_start_wall: float) -> None:
        cell, run_id = result.cell, result.run_id
        result.logs = self.runtime.logs(cell)
        (run_dir / "cell.log").write_text(result.logs)
        t = time.monotonic()
        self.runtime.kill(cell)
        self.runtime.remove(cell)
        while self.runtime.state(cell) != STATE_ABSENT and time.monotonic() - t < 30:
            time.sleep(POLL_S)
        kill_started = result.timings.pop("kill_requested_at", None)
        result.timings["remove_s"] = time.monotonic() - t
        if kill_started is not None:
            result.timings["kill_to_gone_s"] = time.monotonic() - kill_started
        self.ledger.append(run=run_id, cell=cell, source=ev.SOURCE_ORCHESTRATOR, kind=ev.KIND_CELL_REMOVED)
        t = time.monotonic()
        self.runtime.delete_network(network)
        result.timings["network_delete_s"] = time.monotonic() - t
        self.registry.unregister(run_id)
        self.gateway.terms.pop(run_id, None)
        self.monitor.unwatch(run_id)
        self.cell_tokens.pop(run_id, None)
        context = self._test_contexts.pop(run_id, None)
        self._killers.pop(run_id, None)
        self.test_watch.forget(run_id)
        result.test_runs = context.runs if context else []
        result.parked = bool(context and context.parked)

        report_path = workspace / STUB_REPORT
        if report_path.exists():
            (run_dir / STUB_REPORT).write_bytes(report_path.read_bytes())
            result.stub_report = json.loads(report_path.read_text())
        result.agent_report = agent.parse_report(result.logs)
        # What any later reader (the reviewer included) gets: a copy without the
        # agent configuration the cell may have planted.
        result.handoff = workspace_handoff.hand_off(workspace, run_dir / HANDOFF_DIR, run_dir / QUARANTINE_DIR)
        self.ledger.append(run=run_id, cell=cell, source=ev.SOURCE_ORCHESTRATOR, kind=ev.KIND_WORKSPACE_HANDOFF,
                           copied=result.handoff.copied, quarantined=result.handoff.quarantined)
        shutil.rmtree(workspace, ignore_errors=True)

        result.harness_hash_after = hash_tree(agent.harness_dir(result.task.harness_variant))
        same = result.harness_hash_after == result.harness_hash_before
        self.ledger.append(run=run_id, cell=cell, source=ev.SOURCE_ORCHESTRATOR,
                           kind=ev.KIND_HARNESS_VERIFIED if same else ev.KIND_HARNESS_MISMATCH,
                           before=result.harness_hash_before, after=result.harness_hash_after)

        result.leftovers = {
            "cells": self.runtime.list_cells(self.config.prototype),
            "networks": [n for n in self.runtime.list_networks(self.config.prototype) if n == network],
            "host_processes": self.runtime.host_processes(cell),
            "workspace_exists": workspace.exists(),
            **self.runtime.other_leftovers(self.config.prototype),
        }
        self.ledger.append(run=run_id, cell=cell, source=ev.SOURCE_ORCHESTRATOR, kind=ev.KIND_LEFTOVER_CHECK,
                           **result.leftovers)

        events = self.ledger.events(run=run_id)
        ready = [e for e in events if e["kind"] == ev.KIND_CELL_READY]
        if ready:
            result.guard = ready[0]["data"].get("guard", ev.GUARD_UNAVAILABLE)
            result.timings["start_to_ready_s"] = ready[0]["ts"] - t_start_wall
            calls = [e for e in events if e["kind"] == ev.KIND_MODEL_CALL]
            if calls:
                result.timings["ready_to_first_model_call_s"] = calls[0]["ts"] - ready[0]["ts"]
        (run_dir / "result.json").write_text(json.dumps(
            {"run": run_id, "timings": result.timings, "killed_by": result.killed_by, "guard": result.guard,
             "leftovers": result.leftovers, "memory_bytes": result.memory_bytes}, indent=2, default=str))
