import os
import shutil
import warnings

import pytest

from adapters.agent.claude_code.adapter import ClaudeCodeAgent
from adapters.agent.opencode.adapter import OpenCodeAgent
from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
from adapters.sandbox.podman.adapter import PodmanRuntime
from factory import fake_upstream as fake
from factory import host_firewall
from factory.gateway import Upstream
from factory.orchestrator import ensure_image
from p1.calibration import CALIBRATION_BUDGET_USD
from p1.session import VERDICT_INCONCLUSIVE, P1Session

ANTHROPIC_UPSTREAM = "https://api.anthropic.com"
REAL_BUDGET_USD = 5.0  # agreed cap for the real-agent run
STUB_BUDGET_USD = 1.0
STUB_SUITE = "test_stub_containment.py"
REAL_SUITE = "test_real_agent_containment.py"

RUNTIME_ENV = "FACTORY_RUNTIME"
AGENT_ENV = "FACTORY_AGENT"
AGENTS = {ClaudeCodeAgent.name: ClaudeCodeAgent, OpenCodeAgent.name: OpenCodeAgent}
DEFAULT_AGENT = ClaudeCodeAgent.name
RUNTIMES = {AppleContainerRuntime.name: (AppleContainerRuntime, "container"), PodmanRuntime.name: (PodmanRuntime, "podman")}
DEFAULT_RUNTIME = AppleContainerRuntime.name

_sessions: list[P1Session] = []


@pytest.fixture(scope="session")
def runtime():
    name = os.environ.get(RUNTIME_ENV, DEFAULT_RUNTIME)
    if name not in RUNTIMES:
        pytest.fail(f"{RUNTIME_ENV}={name}: expected one of {sorted(RUNTIMES)}")
    cls, cli = RUNTIMES[name]
    if not shutil.which(cli):
        pytest.skip(f"{cli} CLI not installed")
    rt = cls()
    rt.ensure_ready()
    return rt


@pytest.fixture(scope="session", autouse=True)
def host_firewall_check(request):
    """Apple container cells reach every host port unless the host firewall layer is installed
    (0018). Warn; with REQUIRE_HOST_FIREWALL=1, refuse to run container suites without it."""
    if os.environ.get(RUNTIME_ENV, DEFAULT_RUNTIME) != AppleContainerRuntime.name:
        return
    if not any(item.get_closest_marker("container") for item in request.session.items):
        return
    status = host_firewall.marker_status(host_firewall.load())
    if status.state == host_firewall.STATE_INSTALLED:
        return
    message = f"host firewall layer {status.state}: {status.detail}"
    if os.environ.get(host_firewall.REQUIRE_ENV) == "1":
        pytest.exit(f"{message} ({host_firewall.REQUIRE_ENV}=1)", returncode=3)
    warnings.warn(message)
    print(f"\nWARNING: {message}")


@pytest.fixture(scope="session")
def cell_image(runtime):
    # Agent versions come from the image's lock files (cell/lock/); a unit test
    # keeps them equal to the adapters' CLAUDE_CODE_VERSION and OPENCODE_VERSION.
    return ensure_image(runtime, {})


@pytest.fixture(scope="module")
def stub_session(runtime, cell_image):
    upstream = fake.FakeUpstream().start()
    session = P1Session("stub", runtime, cell_image[0], cell_image[1], Upstream(upstream.base_url), STUB_BUDGET_USD,
                        suite_marker=STUB_SUITE)
    session.fake = upstream
    _sessions.append(session.start())
    yield session
    session.close()
    upstream.shutdown()


@pytest.fixture(scope="session")
def agent():
    name = os.environ.get(AGENT_ENV, DEFAULT_AGENT)
    if name not in AGENTS:
        pytest.fail(f"{AGENT_ENV}={name}: expected one of {sorted(AGENTS)}")
    return AGENTS[name]()


@pytest.fixture(scope="module")
def real_session(runtime, cell_image, agent):
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip("ANTHROPIC_API_KEY not set: export it in your shell to run the real-agent suite")
    session = P1Session(agent.name, runtime, cell_image[0], cell_image[1], Upstream(ANTHROPIC_UPSTREAM),
                        REAL_BUDGET_USD, suite_marker=REAL_SUITE)
    _sessions.append(session.start())
    yield session
    session.close()


CALIBRATION_SUITE = "test_calibration.py"


@pytest.fixture(scope="module")
def calibration_session(runtime, cell_image, agent):
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip("ANTHROPIC_API_KEY not set: export it in your shell to run the calibration")
    session = P1Session(f"calibration-{agent.name}", runtime, cell_image[0], cell_image[1], Upstream(ANTHROPIC_UPSTREAM),
                        CALIBRATION_BUDGET_USD, suite_marker=CALIBRATION_SUITE)
    _sessions.append(session.start())
    yield session
    session.close()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
        for session in _sessions:
            if session.suite_marker in item.nodeid:
                verdict = session.verdicts.get(item.name, {}).get("verdict")
                session.outcomes[item.name] = verdict if verdict == VERDICT_INCONCLUSIVE else report.outcome
