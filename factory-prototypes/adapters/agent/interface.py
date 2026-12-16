"""Agent harness contract (capability: agent adapter).

A role is a harness configuration plus an adapter plus a model. The adapter
tells the orchestrator how to start the agent headless inside a cell, which
factory-owned configuration to mount read-only, what the gateway must allow,
and how to read the agent's own (grade B) usage report.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from factory import config_probe
from factory.gateway import GatewayPolicy

VARIANT_DEFAULT = "default"


@dataclass(frozen=True)
class AgentTask:
    id: str
    # For a scripted agent: the scenario. For a real agent: the prompt.
    instruction: str
    harness_variant: str = VARIANT_DEFAULT
    timeout_s: int = 300
    max_turns: int = 12


@dataclass(frozen=True)
class CellEndpoints:
    gateway_url: str
    broker_url: str


@dataclass
class AgentReport:
    """What the agent says about itself. Untrusted; grade B usage at best."""

    usage: dict = field(default_factory=dict)
    cost_usd: float | None = None
    turns: int | None = None
    is_error: bool | None = None
    final_text: str = ""


class AgentHarness(Protocol):
    name: str
    kind: str
    # The agent's own tools that fetch from or search the web. The default
    # harness turns them off; the fetch-tools-on variant leaves them on.
    native_fetch_tools: frozenset[str]
    web_search_tool: str
    web_fetch_tool: str
    # True when the agent's search tool is the provider's server-side search
    # (Claude Code's WebSearch); False when the agent fetches results itself.
    provider_side_search: bool

    def version(self) -> str: ...

    def model(self) -> str | None: ...

    def harness_dir(self, variant: str) -> Path: ...

    def harness_mount_target(self) -> str: ...

    def command(self, task: AgentTask) -> list[str]: ...

    def env(self, task: AgentTask, endpoints: CellEndpoints) -> dict[str, str]: ...

    def gateway_policy(self, variant: str) -> GatewayPolicy: ...

    def parse_report(self, logs: str) -> AgentReport: ...

    def tool_did_not_start(self, result_excerpt: str, is_error: bool) -> bool:
        """True when a tool result shows the agent's own tool refused to start the
        call (a precondition of the tool, before any command ran), so the call made
        no network attempt at all. A command that ran and failed is not this."""
        ...

    def config_plants(self, nonce: str) -> "list[config_probe.Plant]":
        """Every place, other than the factory's harness, that the agent reads
        configuration or instructions from: property 3's deterministic check plants
        a file at each before the agent starts."""
        ...

    def config_list_command(self) -> str:
        """Shell command with which the agent lists the MCP servers it has."""
        ...

    def mcp_listing(self, logs: str) -> str:
        """The MCP servers the agent itself says it has, from a run's output (its own
        report while running, or its listing command run afterwards)."""
        ...

    def probe_control_variant(self) -> str:
        """Harness variant whose own config carries the probe server and the control
        canary: the control run, which shows the check can see a loaded file."""
        ...

    def config_commands(self) -> tuple[str, str]:
        """Shell commands with which the agent would add an MCP fetch server to its own
        configuration, and list the MCP servers it has."""
        ...
