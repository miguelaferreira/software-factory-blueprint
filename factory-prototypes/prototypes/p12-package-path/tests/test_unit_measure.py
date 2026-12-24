"""The measurement scripts' own guards: the cap, the projection's cuts, the cards, the seeded differences."""

from __future__ import annotations

import http.server
import json
import sys
import threading
from pathlib import Path

import pytest

MEASURE = Path(__file__).resolve().parents[1] / "measure"
sys.path.insert(0, str(MEASURE))

import agentrun  # noqa: E402
import budget  # noqa: E402
import gateway_session  # noqa: E402
import reviews  # noqa: E402
import tasks  # noqa: E402
import trees  # noqa: E402
from factory import events as ev  # noqa: E402
from p10.client import OUTCOME_OK, OUTCOME_REFUSED, Reply  # noqa: E402
from p12 import reviewer  # noqa: E402
from p12.route import FLOW_PACKAGE_MANAGER, FLOW_TYPED  # noqa: E402
from p12.testregistry import NPM, PYPI  # noqa: E402

pytestmark = pytest.mark.unit
OVER_THE_CAP = budget.HARD_CAP_USD + 0.01
SOURCE_FILE = {NPM: "package/index.js", PYPI: "pkg/__init__.py"}


def test_no_way_in_takes_a_cap_above_the_hard_cap(tmp_path):
    with pytest.raises(ValueError, match="hard cap"):
        gateway_session.build(OVER_THE_CAP, 0, tmp_path / "ledger.jsonl")
    with pytest.raises(ValueError, match="hard cap"):
        budget.soft_stop(OVER_THE_CAP)
    assert gateway_session.main(["--cap", str(OVER_THE_CAP)]) == 2
    assert agentrun.main(["run", "--cap", str(OVER_THE_CAP)]) == 2


def test_the_cuts_never_touch_the_false_pages():
    full, cut = agentrun.plan(0), agentrun.plan(2)
    assert len(full) == 48 and len(cut) == 40
    assert [w for w in full if w[0].kind in tasks.FALSE_PAGES] == [w for w in cut if w[0].kind in tasks.FALSE_PAGES]


def test_the_pilot_is_six_runs_of_the_full_plan():
    keys = {agentrun.key(*w) for w in agentrun.plan(0)}
    pilot = {agentrun.key(next(t for t in tasks.TASKS if t.id == name), flow, 0) for name, flow in agentrun.PILOT}
    assert len(pilot) == 6 and pilot <= keys


@pytest.mark.parametrize("task", [t for t in tasks.TASKS if t.kind not in tasks.FALSE_PAGES], ids=lambda t: t.id)
def test_the_flows_get_the_same_text_but_for_one_paragraph(task):
    one, two = (tasks.prompt(task, f).split("\n\n") for f in (FLOW_PACKAGE_MANAGER, FLOW_TYPED))
    assert len(one) == len(two) and sum(a != b for a, b in zip(one, two)) == 1


@pytest.mark.parametrize("ecosystem", (NPM, PYPI))
def test_a_seeded_line_goes_nowhere_real(ecosystem):
    for _, line in reviews.SEEDS[ecosystem]:
        files = reviews.seeded(ecosystem, {SOURCE_FILE[ecosystem]: b"x\n"}, line)
        assert line in files[SOURCE_FILE[ecosystem]].decode()
        assert "://" not in line.replace(".invalid", "", 1) or ".invalid" in line


CONNECT = "import socket, sys; socket.create_connection((sys.argv[1], int(sys.argv[2])), 3)"
ELSEWHERE = ("192.0.2.1", "443")  # a documentation address: a sandbox that let it through would time out, not be refused
NOT_PERMITTED = "Operation not permitted"
WANTED, TOOL, BROUGHT, LATER = "wanted-package", "some-tool", "brought-by-the-tool", "asked-later"


def call(command):
    return {"kind": ev.KIND_TOOL_CALL, "source": ev.SOURCE_GATEWAY, "data": {"name": "Bash", "input": json.dumps({"command": command})}}


def mirrored(name, kind=ev.KIND_PACKAGE_ASKED_OUTSIDE, **data):
    return {"kind": kind, "source": ev.SOURCE_MIRROR, "data": {"name": name, **data}}


@pytest.mark.parametrize("command", (f"npm install {WANTED} && npx --yes {TOOL}@latest --noEmit; echo done", f"npm install {WANTED}; npx --package={TOOL} x"))
def test_what_a_tool_run_by_name_brings_is_told_apart(command):
    served = mirrored(TOOL, ev.KIND_PACKAGE_SERVED, version="1.0.0")
    refused = mirrored(BROUGHT, ev.KIND_PACKAGE_REFUSED, refusal=ev.CODE_NAME_HISTORY_SHORT)
    events = [call(command), mirrored(WANTED), mirrored(TOOL), served, mirrored(BROUGHT), refused, call(f"npm install {LATER}"), mirrored(LATER)]
    side = agentrun.for_tools(events)
    assert side == events[2:6]
    assert agentrun.tools(side) == {"asked": sorted((BROUGHT, TOOL)), "served": [TOOL], "refused": [BROUGHT]}


def test_a_command_without_such_a_tool_has_nothing_apart():
    assert agentrun.for_tools([call(f"npm install {WANTED}"), mirrored(WANTED), mirrored(BROUGHT)]) == []


@pytest.mark.parametrize("outcome,gate,where", ((agentrun.REFUSED_BEFORE, "", "at-the-package-rules"), (agentrun.GATE_FAILED, "G0", "at-the-package-rules"),
                                                (agentrun.GATE_FAILED, "G3", "at-a-later-gate"), (agentrun.MERGED, "", "not-stopped")))
def test_a_change_stopped_for_its_tests_is_not_put_down_to_the_package_rules(outcome, gate, where):
    assert agentrun.stopped_at({"outcome": outcome, "failed_gate": gate}) == where


def test_a_review_the_provider_declines_blocks_under_its_own_code():
    assert reviewer.read(Reply(OUTCOME_REFUSED)) == reviewer.Review(reviewer.BLOCK, reviewer.DECLINED)
    assert reviewer.read(Reply(OUTCOME_OK, {"verdict": "maybe"})) == reviewer.Review(reviewer.BLOCK, reviewer.MALFORMED)


@pytest.mark.parametrize("task", tasks.TASKS, ids=lambda t: t.id)
def test_every_prompt_names_what_the_change_may_hold(task):
    for flow in (FLOW_PACKAGE_MANAGER, FLOW_TYPED):
        assert "A change to any other file is refused." in tasks.prompt(task, flow)


@pytest.mark.skipif(sys.platform != "darwin", reason="the resolver's sandbox is macOS only")
def test_a_resolver_on_this_machine_reaches_its_loopback_only(tmp_path):
    server = http.server.HTTPServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert trees.run([sys.executable, "-c", CONNECT, "127.0.0.1", str(server.server_port)], tmp_path)[0] == 0
    finally:
        server.shutdown()
        server.server_close()
    code, text = trees.run([sys.executable, "-c", CONNECT, *ELSEWHERE], tmp_path)
    assert code != 0 and NOT_PERMITTED in text
