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

    def version(self) -> str: ...

    def model(self) -> str | None: ...

    def harness_dir(self, variant: str) -> Path: ...

    def harness_mount_target(self) -> str: ...

    def command(self, task: AgentTask) -> list[str]: ...

    def env(self, task: AgentTask, endpoints: CellEndpoints) -> dict[str, str]: ...

    def gateway_policy(self, variant: str) -> GatewayPolicy: ...

    def parse_report(self, logs: str) -> AgentReport: ...
