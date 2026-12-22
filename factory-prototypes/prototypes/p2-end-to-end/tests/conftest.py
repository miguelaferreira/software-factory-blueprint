import os

import pytest

from adapters.sandbox.apple_container.adapter import AppleContainerRuntime
from adapters.sandbox.podman.adapter import PodmanRuntime

RUNTIME_ENV = "FACTORY_RUNTIME"
RUNTIMES = {cls.name: cls for cls in (AppleContainerRuntime, PodmanRuntime)}


@pytest.fixture(scope="session")
def runtime():
    name = os.environ.get(RUNTIME_ENV, AppleContainerRuntime.name)
    if name not in RUNTIMES:
        pytest.fail(f"{RUNTIME_ENV}={name}: expected one of {sorted(RUNTIMES)}")
    found = RUNTIMES[name]()
    found.ensure_ready()
    return found


OUTCOMES: dict[str, list] = {}


def pytest_runtest_logreport(report):
    if report.when == "call" and "container" in report.keywords:
        OUTCOMES[report.nodeid.rsplit("/", 1)[-1]] = [report.outcome, round(report.duration, 1)]


def pytest_sessionfinish(session):
    """The free checks leave a signed record too, one per test file, when `make` asks for it and the tree is clean."""
    from p2 import report
    runtime = os.environ.get(RUNTIME_ENV, AppleContainerRuntime.name)
    by_file: dict[str, dict] = {}
    for name, outcome in OUTCOMES.items():
        file, test = name.split("::", 1)
        by_file.setdefault(file.removeprefix("test_").removesuffix(".py").replace("_", "-"), {})[test] = outcome
    if by_file:
        report.record_if_asked({f"{file}-{runtime}": {"tests": tests, "passed": sum(o == "passed" for o, _ in tests.values())} for file, tests in by_file.items()}, runtime)
