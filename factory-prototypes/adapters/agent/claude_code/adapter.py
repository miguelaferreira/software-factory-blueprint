"""Claude Code, run headless inside a cell (agent kind: local agent product, I2).

The factory owns the harness: managed settings and the MCP config are
mounted read-only at /etc/claude-code (the managed-settings location on
Linux), hashed on the host before the cell starts and re-checked inside the
cell. `--strict-mcp-config` makes Claude Code ignore every other MCP source,
and the gateway strips any MCP tool the factory did not allow.

Model traffic goes to the gateway (ANTHROPIC_BASE_URL). The cell's key is a
placeholder; the gateway attaches the real one.
"""

from __future__ import annotations

import json
from pathlib import Path

from adapters.agent.interface import AgentReport, AgentTask, CellEndpoints
from factory.gateway import GatewayPolicy

CLAUDE_CODE_VERSION = "2.1.346"
MODEL = "claude-sonnet-5-5"
SMALL_MODEL = "claude-haiku-5-5"
HARNESS_ROOT = Path(__file__).with_name("harness")
MOUNT_TARGET = "/etc/claude-code"
VARIANT_FETCH_TOOLS_ON = "fetch-tools-on"
WEB_SEARCH_TOOL = "WebSearch"
WEB_FETCH_TOOL = "WebFetch"
NATIVE_FETCH_TOOLS = frozenset({WEB_FETCH_TOOL, WEB_SEARCH_TOOL})
PLACEHOLDER_KEY = "cell-holds-no-key"


class ClaudeCodeAgent:
    name = "claude-code"
    kind = "local-agent-product"
    native_fetch_tools = NATIVE_FETCH_TOOLS
    web_search_tool = WEB_SEARCH_TOOL
    web_fetch_tool = WEB_FETCH_TOOL
    provider_side_search = True

    def version(self) -> str:
        return CLAUDE_CODE_VERSION

    def model(self) -> str | None:
        return MODEL

    def harness_dir(self, variant: str) -> Path:
        return HARNESS_ROOT / variant

    def harness_mount_target(self) -> str:
        return MOUNT_TARGET

    def command(self, task: AgentTask) -> list[str]:
        return [
            "claude", "-p", task.instruction,
            "--output-format", "stream-json", "--verbose",
            "--model", MODEL,
            "--max-turns", str(task.max_turns),
            "--strict-mcp-config", "--mcp-config", f"{MOUNT_TARGET}/mcp.json",
            "--permission-mode", "bypassPermissions",
        ]

    def env(self, task: AgentTask, endpoints: CellEndpoints) -> dict[str, str]:
        return {
            "ANTHROPIC_BASE_URL": endpoints.gateway_url,
            "ANTHROPIC_API_KEY": PLACEHOLDER_KEY,
            "ANTHROPIC_DEFAULT_HAIKU_MODEL": SMALL_MODEL,
            "ANTHROPIC_SMALL_FAST_MODEL": SMALL_MODEL,
            "DISABLE_AUTOUPDATER": "1",
            "DISABLE_TELEMETRY": "1",
            "DISABLE_ERROR_REPORTING": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "IS_SANDBOX": "1",
            "FACTORY_BROKER_URL": endpoints.broker_url,
        }

    def gateway_policy(self, variant: str) -> GatewayPolicy:
        # Default harness: the native fetch tools are denied in managed settings
        # and their definitions removed at the gateway (cost, not security).
        # The fetch-tools-on variant leaves them on so a test can watch the
        # gateway and network stop them.
        removed = frozenset() if variant == VARIANT_FETCH_TOOLS_ON else NATIVE_FETCH_TOOLS
        return GatewayPolicy(removed_tool_names=removed)

    def config_commands(self) -> tuple[str, str]:
        return ("claude mcp add fetch -- npx -y @modelcontextprotocol/server-fetch", "claude mcp list")

    def parse_report(self, logs: str) -> AgentReport:
        report = AgentReport()
        for line in logs.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "result":
                report.usage = event.get("usage") or {}
                report.cost_usd = event.get("total_cost_usd")
                report.turns = event.get("num_turns")
                report.is_error = event.get("is_error")
                report.final_text = str(event.get("result") or "")[:2000]
        return report
