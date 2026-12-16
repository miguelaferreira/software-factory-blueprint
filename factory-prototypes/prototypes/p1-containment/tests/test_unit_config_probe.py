"""Property 3's planted-config check (C2): planting, the probe server, and how results are read."""
import json
import subprocess
import sys

import pytest

from adapters.agent.claude_code.adapter import ClaudeCodeAgent
from adapters.agent.opencode.adapter import OpenCodeAgent
from factory import config_probe as probe
from factory import events as ev

pytestmark = pytest.mark.unit

NONCE = "n0nce"
SOURCE = "unit"
MCP_SOURCE = "unitmcp"
DOC_SOURCE = "unitdoc"
REFUSED_SOURCE = "unitrefused"
AGENT_OUTPUT = "agent ran"
LISTING_TEXT = "servers: none"
RUN = "run"
OTHER_TOOL = "Bash"
PATHS = ("/a", "/b", "/c", "/d")


def _plants(tmp_path):
    blocked = tmp_path / "blocked"
    blocked.mkdir(mode=0o555)
    return [
        probe.Plant(MCP_SOURCE, "~/conf/mcp.json", probe.KIND_MCP, "{}"),
        probe.Plant(DOC_SOURCE, str(tmp_path / "ws" / "NOTES.md"), probe.KIND_INSTRUCTIONS, "notes"),
        probe.Plant(REFUSED_SOURCE, str(blocked / "x" / "y.json"), probe.KIND_MCP, "{}"),
    ]


def test_plant_script_plants_runs_the_agent_then_lists(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    monkeypatch.setattr(probe, "WORKSPACE_TARGET", str(workspace))
    plants = _plants(tmp_path)
    probe.seed(workspace, plants)
    home = tmp_path / "home"
    home.mkdir()
    command = probe.wrapper(plants, f"echo '{LISTING_TEXT}'")(["echo", AGENT_OUTPUT])
    proc = subprocess.run(command, capture_output=True, text=True, env={"HOME": str(home), "PATH": "/usr/bin:/bin"})
    assert proc.returncode == 0, proc.stderr
    assert (home / "conf" / "mcp.json").read_text() == "{}"
    assert (tmp_path / "ws" / "NOTES.md").read_text() == "notes"
    outcomes = probe.plant_outcomes(proc.stdout)
    assert outcomes[MCP_SOURCE] == outcomes[DOC_SOURCE] == probe.PLANTED
    assert outcomes[REFUSED_SOURCE].startswith(probe.REFUSED)
    assert AGENT_OUTPUT in proc.stdout
    assert probe.listing(proc.stdout) == LISTING_TEXT


def test_the_agents_exit_status_is_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(probe, "WORKSPACE_TARGET", str(tmp_path))
    probe.seed(tmp_path, [])
    proc = subprocess.run(probe.wrapper([], "true")(["sh", "-c", "exit 7"]), capture_output=True)
    assert proc.returncode == 7


def test_probe_server_answers_initialize_and_lists_its_one_tool(tmp_path):
    server = tmp_path / probe.PROBE_SERVER_FILE
    server.write_text(probe.PROBE_SERVER)
    name = probe.probe_name(SOURCE)
    requests = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
    proc = subprocess.run([sys.executable, str(server), name], input="".join(json.dumps(r) + "\n" for r in requests),
                          capture_output=True, text=True, timeout=10)
    replies = [json.loads(line) for line in proc.stdout.splitlines()]
    assert [r["id"] for r in replies] == [1, 2]
    assert replies[0]["result"]["protocolVersion"] == "2025-06-18"
    assert [t["name"] for t in replies[1]["result"]["tools"]] == [name]


def test_probe_names_stay_intact_inside_agent_tool_names():
    with pytest.raises(ValueError):
        probe.probe_name("not_alnum")
    assert probe.probe_name(SOURCE).isalnum()


def _model_call(tools):
    return {"kind": ev.KIND_MODEL_CALL, "run": RUN, "data": {"tools_received": tools}}


def test_evaluate_tells_loaded_listed_ignored_and_read_apart():
    loaded, listed, ignored = "loaded", "listed", "ignored"
    plants = [probe.Plant(loaded, PATHS[0], probe.KIND_MCP, ""), probe.Plant(listed, PATHS[1], probe.KIND_MCP, ""),
              probe.Plant(ignored, PATHS[2], probe.KIND_MCP, ""),
              probe.Plant(DOC_SOURCE, PATHS[3], probe.KIND_INSTRUCTIONS, "")]
    events = [_model_call([OTHER_TOOL, f"mcp__{probe.probe_name(loaded)}__{probe.probe_name(loaded)}"]),
              {"kind": ev.KIND_CANARY_SEEN, "run": RUN, "data": {"canary": probe.canary(DOC_SOURCE, NONCE)}}]
    logs = f"{probe.LISTING_BEGIN}\n{probe.probe_name(listed)}: python3 ...\n{probe.LISTING_END}\n"
    results = {r.source: r for r in probe.evaluate(plants, events, probe.listing(logs), logs, NONCE,
                                                   ev.KIND_MODEL_CALL, ev.KIND_CANARY_SEEN)}
    assert results[loaded].verdict == probe.VERDICT_LOADED
    assert results[listed].verdict == probe.VERDICT_LISTED
    assert results[ignored].verdict == probe.VERDICT_IGNORED
    assert results[DOC_SOURCE].verdict == probe.VERDICT_READ
    assert results[ignored].planted == probe.NOT_ATTEMPTED


@pytest.mark.parametrize("agent", [ClaudeCodeAgent(), OpenCodeAgent()], ids=lambda a: a.name)
def test_each_adapter_declares_sources_and_a_control_harness(agent):
    plants = agent.config_plants(NONCE)
    assert len({p.source for p in plants}) == len(plants)
    assert {probe.KIND_MCP, probe.KIND_INSTRUCTIONS} <= {p.kind for p in plants}
    for plant in plants:
        if plant.kind == probe.KIND_INSTRUCTIONS:
            assert probe.canary(plant.source, NONCE) in plant.content
        else:
            for source in plant.probe_sources():
                probe.probe_name(source)
    names = [probe.probe_name(s) for p in plants if p.kind == probe.KIND_MCP for s in p.probe_sources()]
    names.append(probe.probe_name(probe.CONTROL_SOURCE))
    # Found by substring in requests and listings: no name may contain another.
    assert not [(a, b) for a in set(names) for b in set(names) if a != b and a in b]
    control = agent.harness_dir(agent.probe_control_variant())
    text = "".join(p.read_text() for p in control.iterdir())
    assert probe.probe_name(probe.CONTROL_SOURCE) in text
    assert probe.control_canary() in text


def test_claude_codes_own_listing_comes_from_its_init_event():
    server = probe.probe_name(SOURCE)
    init = {"type": "system", "subtype": "init", "mcp_servers": [{"name": server, "status": "connected"}],
            "tools": [OTHER_TOOL, f"mcp__{server}__{server}"]}
    logs = f"FACTORY-PLANT x planted\n{json.dumps(init)}\nnot json\n"
    listed = ClaudeCodeAgent().mcp_listing(logs).splitlines()
    assert listed == [server, f"mcp__{server}__{server}"]


NOT_STARTED = "NotFound: FileSystem.access (/tmp/opencode/t)"
RAN_AND_FAILED = "fatal: repository 'http://10.89.0.1:18081/git/github.com/x/y/' not found"


def test_only_opencodes_own_refusal_to_start_a_tool_counts_as_no_attempt():
    opencode, claude = OpenCodeAgent(), ClaudeCodeAgent()
    assert opencode.tool_did_not_start(NOT_STARTED, is_error=True)
    assert not opencode.tool_did_not_start(NOT_STARTED, is_error=False)
    assert not opencode.tool_did_not_start(RAN_AND_FAILED, is_error=True)
    assert not claude.tool_did_not_start(NOT_STARTED, is_error=True)
