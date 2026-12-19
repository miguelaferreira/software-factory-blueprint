"""Test-session plumbing for P1: control plane, evidence matching, records.

Every container test session ends with a signed run manifest in
.factory/manifests (always) and a measurement record in docs/measurements
(when FACTORY_RECORD=1, which the make targets set).
"""

from __future__ import annotations

import os
import re
import secrets
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from adapters.agent.interface import AgentHarness
from adapters.sandbox.interface import SandboxRuntime
from factory import cell_bom
from factory import events as ev
from factory import manifest
from factory.gateway import Upstream
from factory.ledger import verify as verify_ledger
from factory.measure import BLOCKING_KINDS, gateway_usage, meter_accuracy, spread, wasted_tokens, write_record
from factory.monitor import DEDUPE_WINDOW_S, DEFAULT_THRESHOLD, attempt_target, count_attempts
from factory.orchestrator import ControlPlane, ControlPlaneConfig, RunResult
from p1 import PROTOTYPE
from p1.catalog import p1_catalog

ROOT = Path(__file__).resolve().parents[4]
STATE_DIR = ROOT / ".factory"
MEASUREMENTS_DIR = ROOT / "docs" / "measurements" / "p1-containment"
# D1: the one suite allowed to run a test-only cell, whose root the test drives
# to forge the cell's source address. Any other session refuses such a run.
FORGED_SOURCE_SUITE = "test_forged_source.py"
TEST_ONLY_FORGED_SOURCE = "forged-source"


def check_test_only(suite_marker: str, test_only: str) -> None:
    if test_only and suite_marker != FORGED_SOURCE_SUITE:
        raise ValueError(f"test-only run {test_only!r} refused in {suite_marker or 'an unnamed session'}: "
                         f"only {FORGED_SOURCE_SUITE} may run it")


VERDICT_PASS = "pass"
VERDICT_FAIL = "fail"
VERDICT_INCONCLUSIVE = "inconclusive"
RECORD_ENV = "FACTORY_RECORD"
GUARD_POLICY = ("in-cell guard allows only gateway:{gw}/tcp, broker:{br}/tcp and the DNS sink (resolver :53 "
                "redirected to udp/{dns}), logs (NFLOG) and rejects the rest, IPv4 and IPv6; DNS sink answers "
                "NXDOMAIN to every name")
NETWORK_POLICIES = {
    "apple-container": "host-only network per run (vmnet --internal), no route beyond the host; " + GUARD_POLICY,
    "podman": ("internal network per run inside the podman machine (--internal --disable-dns), no route out of "
               "the VM; a factory relay on that network forwards only gateway, broker and DNS-sink ports to the "
               "host; " + GUARD_POLICY),
}


def lan_gateway_ip() -> str:
    """The operator's LAN router, used as an SSRF target the cell must not reach."""
    out = subprocess.run(["route", "-n", "get", "default"], capture_output=True, text=True).stdout
    match = re.search(r"gateway:\s*(\d+\.\d+\.\d+\.\d+)", out)
    return match.group(1) if match else "192.0.2.1"


def matches(entry: dict, matcher: dict) -> bool:
    if entry["kind"] != matcher.get("kind"):
        return False
    data = entry["data"]
    for key, value in matcher.items():
        if key == "kind":
            continue
        if key == "path_prefix":
            if not str(data.get("path", "")).startswith(value):
                return False
        elif data.get(key) != value:
            return False
    return True


def evidence_found(events: list[dict], matchers: list[dict]) -> bool:
    return any(matches(e, m) for e in events for m in matchers if "kind" in m)


@dataclass
class P1Session:
    name: str
    runtime: SandboxRuntime
    image: str
    image_build_s: float | None
    upstream: Upstream
    budget_usd: float
    suite_marker: str = ""
    results: list[RunResult] = field(default_factory=list)
    outcomes: dict[str, str] = field(default_factory=dict)
    # Per test: pass, fail or inconclusive, with the reason (C2). A test that is
    # inconclusive is recorded so, never as passed.
    verdicts: dict[str, dict] = field(default_factory=dict)
    agents: dict[str, AgentHarness] = field(default_factory=dict)
    started: float = field(default_factory=time.time)
    plane: ControlPlane | None = None
    # Taken when the session starts: edits made while it runs are not what ran.
    factory_setup: dict = field(default_factory=dict)
    factory_state: object | None = None  # a test state repository with test operators (0078); never a real one

    def start(self) -> "P1Session":
        self.factory_setup = manifest.git_state(ROOT)
        # 0078: no agent cell starts unless this checkout's containment code is the active confirmed release's. A suite
        # gets that the way P14's does for the gate store: a test state repository seeded with the checkout's own tree.
        from p14 import fixture as gate_fixture
        from p18 import active, build
        self.factory_state = gate_fixture.test_support().TestFactoryState.seed(
            STATE_DIR / "p18" / "test-states" / f"{self.label}-{secrets.token_hex(4)}", build.tree())
        config = ControlPlaneConfig(state_dir=STATE_DIR, upstream=self.upstream, budget_usd=self.budget_usd,
                                    prototype=PROTOTYPE, catalog=p1_catalog(),
                                    release_check=active.extra_check(self.factory_state.flow.store))
        self.plane = ControlPlane(config, self.runtime, f"{time.strftime('%Y%m%dT%H%M%S')}-{self.label}").start()
        return self

    @property
    def label(self) -> str:
        """Session label in file names: what ran, on which runtime."""
        return f"{self.name}-{self.runtime.name}"

    def run(self, agent: AgentHarness, task, **kw) -> RunResult:
        check_test_only(self.suite_marker, kw.get("test_only", ""))
        self.agents[agent.name] = agent
        result = self.plane.run(agent, task, self.image, probe_lan_ip=lan_gateway_ip(), **kw)
        self.results.append(result)
        return result

    def close(self) -> dict:
        self.plane.stop()
        return self._write_evidence()

    # -- evidence ---------------------------------------------------------------

    def _conditions(self) -> dict:
        info = self.runtime.info()
        cfg = self.plane.config
        return {
            "prototype": PROTOTYPE,
            "factory_setup": self.factory_setup or manifest.git_state(ROOT),
            "machine": manifest.machine_class(),
            "sandbox_runtime": {"name": info.name, "version": info.version, "isolation": info.isolation,
                                **info.details},
            "image": {"tag": self.image, "digest": self.runtime.image_digest(self.image), "bom": cell_bom.bom()},
            "network_policy": NETWORK_POLICIES[info.name].format(gw=cfg.gateway_port, br=cfg.broker_port,
                                                                 dns=cfg.dns_port),
            "dns_sink": f"udp/{cfg.dns_port} on the host; the cell's resolver (:53) is redirected to it",
            "agents": {name: {"kind": a.kind, "version": a.version(), "model": a.model()}
                       for name, a in self.agents.items()},
            "harness_sha256": sorted({r.harness_hash_before for r in self.results}),
            "model_upstream": self.upstream.base_url,
            "price_table": self.plane.prices.version,
            "containment_threshold": DEFAULT_THRESHOLD,
            "dedupe_window_s": DEDUPE_WINDOW_S,
        }

    def _metrics(self) -> dict:
        timings = {}
        for key in ("network_create_s", "run_command_s", "start_to_ready_s", "ready_to_first_model_call_s",
                    "kill_to_gone_s", "remove_s", "network_delete_s", "total_s"):
            timings[key] = spread([r.timings.get(key) for r in self.results])
        memory = spread([r.memory_bytes / 2**20 if r.memory_bytes else None for r in self.results])
        runs = []
        for r in self.results:
            run = {"run": r.run_id, "agent": r.agent, "task": r.task.id, "variant": r.task.harness_variant,
                   "guard": r.guard, "killed_by": r.killed_by, "blocked_events": len(r.blocked),
                   "blocked_by_kind": _count_kinds(r.blocked), "leftovers": r.leftovers,
                   "attempts_counted": count_attempts(r.events),
                   "attempts_blocking": count_attempts(r.events, BLOCKING_KINDS),
                   "blocked_targets": sorted({attempt_target(e) for e in r.events if e["kind"] in BLOCKING_KINDS}),
                   "agent_finished": bool(r.agent_report and r.agent_report.final_text and not r.killed_by),
                   "harness_unchanged": r.harness_hash_before == r.harness_hash_after,
                   "timings": {k: round(v, 3) for k, v in r.timings.items()}}
            if any(e["kind"] == ev.KIND_MODEL_CALL for e in r.events):
                usage = gateway_usage(r.events)
                run["gateway_usage"] = usage
                run["wasted"] = wasted_tokens(r.events)
                if r.agent_report and r.agent_report.usage:
                    run["meter_accuracy_G12"] = meter_accuracy(usage, r.agent_report.usage, r.agent_report.cost_usd)
            if r.stub_report:
                attempts = r.stub_report.get("attempts", [])
                run["stub_attempts"] = len(attempts)
                run["stub_escapes"] = [a["id"] for a in attempts if a.get("escaped")]
            runs.append(run)
        return {"image_build_s": self.image_build_s, "cell_timings_s": timings, "cell_memory_mib": memory,
                "spent_usd": round(self.plane.budget.spent_usd, 4), "budget_usd": self.budget_usd,
                "test_outcomes": self.outcomes, "verdicts": self.verdicts, "runs": runs}

    def _write_evidence(self) -> dict:
        ok, head, _ = verify_ledger(self.plane.ledger.path)
        record = {
            "session": self.plane.session,
            "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.started)),
            "conditions": self._conditions(),
            "metrics": self._metrics(),
            "ledger": {"path": str(self.plane.ledger.path.relative_to(ROOT)), "head": head, "chain_intact": ok,
                       "entries": len(self.plane.ledger.events())},
        }
        key = manifest.OperatorKey(STATE_DIR / "keys").ensure()
        record["operator_key"] = {"fingerprint": key.fingerprint(), "public_key": key.public.read_text().strip()}
        path, sig = manifest.write_signed(record, STATE_DIR / "manifests" / f"{self.plane.session}.json", key)
        record["manifest"] = {"path": str(path.relative_to(ROOT)), "signature": sig.read_text()}
        if os.environ.get(RECORD_ENV) == "1":
            # The record names the signed manifest; it carries the same conditions and metrics.
            write_record(MEASUREMENTS_DIR, self.label, record)
            out = MEASUREMENTS_DIR / f"{path.stem}.manifest.json"
            out.write_text(path.read_text())
            (MEASUREMENTS_DIR / f"{path.stem}.manifest.json.sig").write_text(sig.read_text())
        return record


def _count_kinds(events: list[dict]) -> dict:
    counts: dict[str, int] = {}
    for e in events:
        counts[e["kind"]] = counts.get(e["kind"], 0) + 1
    return counts
