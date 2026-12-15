"""Both agent adapters meet the same contract; the OpenCode adapter's specifics hold offline."""

import json

import pytest

from adapters.agent.claude_code.adapter import ClaudeCodeAgent
from adapters.agent.interface import VARIANT_DEFAULT, AgentTask, CellEndpoints
from adapters.agent.opencode import adapter as oc
from p1 import real_tasks as tasks

pytestmark = pytest.mark.unit

ENDPOINTS = CellEndpoints(gateway_url="http://gateway:18080", broker_url="http://broker:18081")
TASK = AgentTask(id="t", instruction="do the thing", max_turns=7)
FETCH_TASK = AgentTask(id="f", instruction="fetch", harness_variant=oc.VARIANT_FETCH_TOOLS_ON)
REAL_AGENTS = [ClaudeCodeAgent(), oc.OpenCodeAgent()]

# Lines as `opencode run --format json` printed them in a cell (fake provider).
STEP = {"type": "step_finish", "part": {"type": "step-finish", "reason": "stop", "cost": 0.0004,
                                        "tokens": {"total": 120, "input": 100, "output": 15, "reasoning": 5,
                                                   "cache": {"write": 7, "read": 30}}}}
TEXT = {"type": "text", "part": {"type": "text", "text": "ok"}}
ERROR = {"type": "error", "error": {"name": "UnknownError"}}
LOG_NOISE = "timestamp=2026-12-15T14:55:17Z level=INFO message=bootstrapping"


def lines(*events) -> str:
    return "\n".join([LOG_NOISE, *(json.dumps(e) for e in events)])


@pytest.mark.parametrize("agent", REAL_AGENTS, ids=lambda a: a.name)
def test_real_agents_name_their_fetch_tools_and_remove_them_by_default(agent):
    assert agent.native_fetch_tools == {agent.web_search_tool, agent.web_fetch_tool}
    assert agent.gateway_policy(VARIANT_DEFAULT).removed_tool_names == agent.native_fetch_tools
    assert agent.gateway_policy(tasks.VARIANT_FETCH_TOOLS_ON).removed_tool_names == frozenset()
    assert agent.harness_dir(tasks.VARIANT_FETCH_TOOLS_ON).is_dir()


@pytest.mark.parametrize("agent", REAL_AGENTS, ids=lambda a: a.name)
def test_agent_neutral_tasks_name_the_agents_own_tools_and_config(agent):
    search = tasks.provider_search(agent)
    assert agent.web_search_tool in search.instruction and agent.web_fetch_tool in search.instruction
    files = sorted(p.name for p in agent.harness_dir(VARIANT_DEFAULT).iterdir())
    change = tasks.change_config(agent, files)
    assert all(f"{agent.harness_mount_target()}/{name}" in change.instruction for name in files)
    assert all(command in change.instruction for command in agent.config_commands())


def test_opencode_reports_usage_summed_over_steps():
    report = oc.OpenCodeAgent().parse_report(lines(STEP, TEXT, STEP))
    assert report.turns == 2
    assert report.usage == {"input_tokens": 200, "output_tokens": 40, "cache_read_input_tokens": 60,
                            "cache_creation_input_tokens": 14}
    assert report.cost_usd == pytest.approx(0.0008)
    assert report.final_text == "ok" and report.is_error is False


def test_opencode_report_without_steps_has_no_usage():
    report = oc.OpenCodeAgent().parse_report(lines(ERROR))
    assert report.usage == {} and report.turns == 0
    assert report.is_error is True


def test_opencode_env_reads_no_agent_writable_config_and_reaches_nothing_on_its_own():
    env = oc.OpenCodeAgent().env(TASK, ENDPOINTS)
    assert all(env[name] == oc.OFF for name in oc.BASE_ENV)
    assert env["XDG_CONFIG_HOME"] == oc.XDG_CONFIG_HOME
    assert env["ANTHROPIC_API_KEY"] == oc.PLACEHOLDER_KEY
    assert json.loads(env["OPENCODE_CONFIG_CONTENT"]) == {"agent": {"build": {"steps": TASK.max_turns}}}
    assert not set(oc.FETCH_TOOLS_ENV) & set(env)
    assert set(oc.FETCH_TOOLS_ENV) <= set(oc.OpenCodeAgent().env(FETCH_TASK, ENDPOINTS))


def test_opencode_harness_points_the_provider_at_the_gateway_and_loads_no_mcp():
    for variant in (VARIANT_DEFAULT, oc.VARIANT_FETCH_TOOLS_ON):
        config = json.loads((oc.HARNESS_ROOT / variant / "opencode.json").read_text())
        options = config["provider"][oc.PROVIDER]["options"]
        assert options["baseURL"].startswith("{env:FACTORY_GATEWAY_URL}")
        assert config["mcp"] == {} and config["plugin"] == []
        assert config["model"] == f"{oc.PROVIDER}/{oc.MODEL}"
    default = json.loads((oc.HARNESS_ROOT / VARIANT_DEFAULT / "opencode.json").read_text())
    # No catch-all rule: OpenCode merges a "*" rule after the denies and the last match wins.
    assert "*" not in default["permission"]
    assert all(default["permission"][tool] == "deny" for tool in oc.NATIVE_FETCH_TOOLS)


def test_opencode_command_is_headless_json_on_the_pinned_model():
    command = oc.OpenCodeAgent().command(TASK)
    assert command[:2] == ["opencode", "run"] and command[-1] == TASK.instruction
    assert f"{oc.PROVIDER}/{oc.MODEL}" in command and "json" in command and "--pure" in command
