"""The measurement scripts' own guards: the cap, the projection's cuts, the cards, the seeded differences."""

from __future__ import annotations

import http.server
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
