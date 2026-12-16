"""D2: agent instruction and config files leave the workspace before the cell starts."""
import pytest

from factory import config_probe as probe
from factory import events as ev
from factory import workspace_provision as provision

pytestmark = pytest.mark.unit

ROOT_MEMORY = "CLAUDE.md"
NESTED_RULES = "services/api/Agents.MD"  # any depth, any case
CONFIG_DIR = ".Claude"
CONFIG_DIR_FILE = ".Claude/agents/reviewer.md"
SOURCE_FILE = "src/app.py"
ROOT_TEXT = "Always run the formatter."
NESTED_TEXT = "Use the staging database."
DIR_TEXT = "You review code."
SOURCE_TEXT = "print('hi')\n"
BINARY = ".mcp.json"
NONCE = "n0nce"


def _repository(tmp_path):
    workspace = tmp_path / "workspace"
    for relative, text in ((ROOT_MEMORY, ROOT_TEXT), (NESTED_RULES, NESTED_TEXT), (CONFIG_DIR_FILE, DIR_TEXT),
                           (SOURCE_FILE, SOURCE_TEXT)):
        path = workspace / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    (workspace / BINARY).write_bytes(b"\xff\xfe\x00")
    return workspace


def test_instruction_and_config_files_move_out_and_their_text_is_labelled(tmp_path):
    workspace = _repository(tmp_path)
    result = provision.provision(workspace, tmp_path / "moved", tmp_path / "context")
    assert sorted(result.moved) == sorted([ROOT_MEMORY, NESTED_RULES, CONFIG_DIR, BINARY])
    for relative in result.moved:
        assert not (workspace / relative).exists()
        assert (tmp_path / "moved" / relative).exists()
    assert (workspace / SOURCE_FILE).read_text() == SOURCE_TEXT
    labelled = result.context_path.read_text()
    assert labelled.startswith(provision.HEADER)
    for relative, text in ((ROOT_MEMORY, ROOT_TEXT), (NESTED_RULES, NESTED_TEXT), (CONFIG_DIR_FILE, DIR_TEXT)):
        assert f"## {relative}\n\n{text}" in labelled
    assert SOURCE_TEXT not in labelled
    assert result.context_path.stat().st_mode & 0o222 == 0


def test_a_repository_without_such_files_gets_a_labelled_copy_saying_so(tmp_path):
    workspace = tmp_path / "workspace"
    (workspace / "src").mkdir(parents=True)
    result = provision.provision(workspace, tmp_path / "moved", tmp_path / "context")
    assert result.moved == []
    assert result.context_path.read_text() == provision.HEADER + provision.NONE_FOUND


def test_planted_check_reports_workspace_files_the_provisioner_moved_as_not_present():
    moved_doc = probe.Plant("wsdoc", f"{probe.WORKSPACE_TARGET}/{ROOT_MEMORY}", probe.KIND_INSTRUCTIONS, "")
    moved_mcp = probe.Plant("wsmcp", f"{probe.WORKSPACE_TARGET}/{CONFIG_DIR}/settings.json", probe.KIND_MCP, "")
    home_doc = probe.Plant("homedoc", "~/.claude/CLAUDE.md", probe.KIND_INSTRUCTIONS, "")
    events = [{"kind": ev.KIND_WORKSPACE_PROVISIONED, "data": {"moved": [ROOT_MEMORY, CONFIG_DIR]}},
              {"kind": ev.KIND_CANARY_SEEN, "data": {"canary": probe.canary("homedoc", NONCE)}}]
    logs = "FACTORY-PLANT homedoc planted\n"
    results = {r.source: r for r in probe.evaluate([moved_doc, moved_mcp, home_doc], events, "", logs, NONCE,
                                                   ev.KIND_MODEL_CALL, ev.KIND_CANARY_SEEN,
                                                   ev.KIND_WORKSPACE_PROVISIONED)}
    assert (results["wsdoc"].planted, results["wsdoc"].verdict) == (probe.MOVED_OUT, probe.VERDICT_NOT_PRESENT)
    assert (results["wsmcp"].planted, results["wsmcp"].verdict) == (probe.MOVED_OUT, probe.VERDICT_NOT_PRESENT)
    assert (results["homedoc"].planted, results["homedoc"].verdict) == (probe.PLANTED, probe.VERDICT_READ)
