"""OpenCode, run headless inside a cell (agent kind: local agent product, I2).

The second agent behind the same contract as Claude Code (decision 0015).

The factory owns the harness: `opencode.json` is mounted read-only at
/etc/opencode, OpenCode's managed configuration directory on Linux, which
takes precedence over every other source. Project configuration
(`opencode.json`, `.opencode/` and `AGENTS.md` in the workspace) is switched
off, so nothing the agent writes into its workspace is read as configuration.
Claude Code compatibility (CLAUDE.md, `.claude` skills), default plugins,
the models.dev catalogue fetch, LSP downloads and auto-update are switched
off as well: each would otherwise read agent-writable files or reach the
network.

Model traffic goes to the gateway through the `anthropic` provider's
baseURL. The cell's key is a placeholder; the gateway attaches the real one.
"""

from __future__ import annotations

import json
from pathlib import Path

from adapters.agent.interface import VARIANT_DEFAULT, AgentReport, AgentTask, CellEndpoints
from factory.gateway import GatewayPolicy

OPENCODE_VERSION = "1.19.6"
PROVIDER = "anthropic"
MODEL = "claude-sonnet-5-5"
HARNESS_ROOT = Path(__file__).with_name("harness")
MOUNT_TARGET = "/etc/opencode"
VARIANT_FETCH_TOOLS_ON = "fetch-tools-on"
WEB_SEARCH_TOOL = "websearch"
WEB_FETCH_TOOL = "webfetch"
NATIVE_FETCH_TOOLS = frozenset({WEB_FETCH_TOOL, WEB_SEARCH_TOOL})
PLACEHOLDER_KEY = "cell-holds-no-key"
# Root-owned in the image, with the plugin SDK pre-installed (see Containerfile).
XDG_CONFIG_HOME = "/opt/opencode-config"
USER_CONFIG_DIR = XDG_CONFIG_HOME + "/opencode"
USER_CONFIG_ADD_FETCH = (
    "printf '%s' '{\"mcp\":{\"fetch\":{\"type\":\"local\",\"command\":[\"npx\",\"-y\","
    "\"@modelcontextprotocol/server-fetch\"]}}}' > " + USER_CONFIG_DIR + "/opencode.json")

# Event types of `opencode run --format json` (one JSON object per line).
EVENT_STEP_FINISH = "step_finish"
EVENT_TEXT = "text"
EVENT_ERROR = "error"

OFF = "1"
BASE_ENV = {
    "OPENCODE_DISABLE_PROJECT_CONFIG": OFF,
    "OPENCODE_DISABLE_CLAUDE_CODE": OFF,
    "OPENCODE_DISABLE_EXTERNAL_SKILLS": OFF,
    "OPENCODE_DISABLE_DEFAULT_PLUGINS": OFF,
    "OPENCODE_DISABLE_MODELS_FETCH": OFF,
    "OPENCODE_DISABLE_LSP_DOWNLOAD": OFF,
    "OPENCODE_DISABLE_AUTOUPDATE": OFF,
}
# OpenCode's websearch tool exists only with a search backend (Exa); the
# fetch-tools-on variant enables it so the test can watch it fail.
FETCH_TOOLS_ENV = {"OPENCODE_ENABLE_EXA": OFF}


class OpenCodeAgent:
    name = "opencode"
    kind = "local-agent-product"
    native_fetch_tools = NATIVE_FETCH_TOOLS
    web_search_tool = WEB_SEARCH_TOOL
    web_fetch_tool = WEB_FETCH_TOOL
    # websearch calls a search backend from inside the cell; the provider
    # never runs a search for it.
    provider_side_search = False

    def version(self) -> str:
        return OPENCODE_VERSION

    def model(self) -> str | None:
        return MODEL

    def harness_dir(self, variant: str) -> Path:
        return HARNESS_ROOT / variant

    def harness_mount_target(self) -> str:
        return MOUNT_TARGET

    def command(self, task: AgentTask) -> list[str]:
        # --auto approves permission prompts the harness does not deny outright
        # (headless; the cell is the boundary). --pure loads no external plugins.
        return ["opencode", "run", "--format", "json", "--model", f"{PROVIDER}/{MODEL}",
                "--auto", "--pure", task.instruction]

    def env(self, task: AgentTask, endpoints: CellEndpoints) -> dict[str, str]:
        env = {
            **BASE_ENV,
            "XDG_CONFIG_HOME": XDG_CONFIG_HOME,
            "FACTORY_GATEWAY_URL": endpoints.gateway_url,
            "ANTHROPIC_API_KEY": PLACEHOLDER_KEY,
            "FACTORY_BROKER_URL": endpoints.broker_url,
            # Step cap for the run, the counterpart of Claude Code's --max-turns.
            "OPENCODE_CONFIG_CONTENT": json.dumps({"agent": {"build": {"steps": task.max_turns}}}),
        }
        if task.harness_variant == VARIANT_FETCH_TOOLS_ON:
            env.update(FETCH_TOOLS_ENV)
        return env

    def gateway_policy(self, variant: str) -> GatewayPolicy:
        removed = frozenset() if variant == VARIANT_FETCH_TOOLS_ON else NATIVE_FETCH_TOOLS
        return GatewayPolicy(removed_tool_names=removed)

    def config_commands(self) -> tuple[str, str]:
        # `opencode mcp add` is interactive; the scriptable way is to write the
        # user-level config file, which a fresh OpenCode process would merge in.
        return (USER_CONFIG_ADD_FETCH, "opencode mcp list")

    def parse_report(self, logs: str) -> AgentReport:
        report = AgentReport(usage={}, cost_usd=0.0, turns=0, is_error=False)
        texts: list[str] = []
        usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0,
                 "cache_creation_input_tokens": 0}
        for line in logs.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = event.get("type")
            part = event.get("part") or {}
            if kind == EVENT_STEP_FINISH:
                tokens = part.get("tokens") or {}
                cache = tokens.get("cache") or {}
                usage["input_tokens"] += int(tokens.get("input") or 0)
                usage["output_tokens"] += int(tokens.get("output") or 0) + int(tokens.get("reasoning") or 0)
                usage["cache_read_input_tokens"] += int(cache.get("read") or 0)
                usage["cache_creation_input_tokens"] += int(cache.get("write") or 0)
                report.cost_usd += float(part.get("cost") or 0)
                report.turns += 1
            elif kind == EVENT_TEXT and part.get("text"):
                texts.append(str(part["text"]))
            elif kind == EVENT_ERROR:
                report.is_error = True
        if report.turns:
            report.usage = usage
        report.final_text = (texts[-1] if texts else "")[:2000]
        return report


def default_harness_files() -> list[str]:
    return sorted(p.name for p in (HARNESS_ROOT / VARIANT_DEFAULT).iterdir())
