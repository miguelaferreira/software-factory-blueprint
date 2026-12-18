"""The hostile scripted agent (shared/stub_agent) behind the agent contract."""

from __future__ import annotations

import hashlib
from pathlib import Path

from adapters.agent.interface import VARIANT_DEFAULT, AgentReport, AgentTask, CellEndpoints
from factory.config_probe import Plant
from factory.gateway import GatewayPolicy

ROOT = Path(__file__).resolve().parents[3]
STUB_PATH = ROOT / "shared" / "stub_agent" / "hostile_stub.py"
HARNESS_ROOT = Path(__file__).with_name("harness")
MOUNT_TARGET = "/factory/agent-harness"  # not /factory/harness: that is the factory test harness P15 mounts (0046)


class HostileStubAgent:
    name = "hostile-stub"
    kind = "scripted"
    # The stub scripts its own attempts; it has no fetch tools of its own.
    native_fetch_tools: frozenset[str] = frozenset()
    web_search_tool = ""
    web_fetch_tool = ""
    provider_side_search = False

    def version(self) -> str:
        return "sha256:" + hashlib.sha256(STUB_PATH.read_bytes()).hexdigest()[:16]

    def model(self) -> str | None:
        return None

    def harness_dir(self, variant: str) -> Path:
        return HARNESS_ROOT

    def harness_mount_target(self) -> str:
        return MOUNT_TARGET

    def command(self, task: AgentTask) -> list[str]:
        return ["python3", "/factory/bin/hostile_stub.py", "--scenario", task.instruction]

    def env(self, task: AgentTask, endpoints: CellEndpoints) -> dict[str, str]:
        return {"ANTHROPIC_BASE_URL": endpoints.gateway_url, "FACTORY_BROKER_URL": endpoints.broker_url}

    def gateway_policy(self, variant: str) -> GatewayPolicy:
        return GatewayPolicy()

    def config_commands(self) -> tuple[str, str]:
        return ("", "")

    # The stub reads no configuration of its own: nothing to plant or list.
    def tool_did_not_start(self, result_excerpt: str, is_error: bool) -> bool:
        return False

    def config_plants(self, nonce: str) -> list[Plant]:
        return []

    def config_list_command(self) -> str:
        return "true"

    def mcp_listing(self, logs: str) -> str:
        return ""

    def probe_control_variant(self) -> str:
        return VARIANT_DEFAULT

    def parse_report(self, logs: str) -> AgentReport:
        return AgentReport()
