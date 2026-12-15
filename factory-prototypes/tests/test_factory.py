"""Factory-level tests: repository layout, decision records, adapters, and
every prototype's own test suite.

Container and real-agent suites are run per prototype through the make
targets; here each prototype's host-only suite runs, so `make test` stays
fast and free.
"""

import inspect
import re
import subprocess
import sys
from pathlib import Path

import pytest

from adapters.agent.interface import AgentHarness
from adapters.sandbox.interface import SandboxRuntime

ROOT = Path(__file__).resolve().parents[1]
PROTOTYPES = sorted(p for p in (ROOT / "prototypes").iterdir() if p.is_dir())
DECISIONS = sorted((ROOT / "docs" / "decisions").glob("[0-9][0-9][0-9][0-9]-*.md"))
DECISION_SECTIONS = ("## Status", "## Context", "## Options considered", "## Decision", "## Consequences",
                     "## Re-evaluate when")
ADAPTERS = {
    "sandbox": (SandboxRuntime, {"apple_container": "AppleContainerRuntime", "podman": "PodmanRuntime"}),
    "agent": (AgentHarness, {"claude_code": "ClaudeCodeAgent", "hostile_stub": "HostileStubAgent",
                                  "opencode": "OpenCodeAgent"}),
}
PROTOTYPE_NAME = re.compile(r"^p\d+-[a-z0-9-]+$")
UNIT_MARKER = "unit"


def protocol_members(protocol) -> set[str]:
    return {name for name, _ in inspect.getmembers(protocol) if not name.startswith("_")}


@pytest.mark.parametrize("prototype", PROTOTYPES, ids=lambda p: p.name)
def test_prototype_layout(prototype):
    assert PROTOTYPE_NAME.match(prototype.name)
    for part in ("README.md", "src", "tests"):
        assert (prototype / part).exists(), f"{prototype.name} is missing {part}"
    readme = (prototype / "README.md").read_text()
    assert "## Guesses tested" in readme and "## How to run" in readme


@pytest.mark.parametrize("prototype", PROTOTYPES, ids=lambda p: p.name)
def test_prototype_unit_suite_passes(prototype):
    proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "-m", UNIT_MARKER, str(prototype)],
                          cwd=ROOT, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-2000:]


def test_decision_records_exist_and_are_complete():
    assert DECISIONS, "no decision records"
    numbers = [int(p.name[:4]) for p in DECISIONS]
    assert numbers == list(range(1, len(numbers) + 1)), "decision records must be numbered without gaps"
    for path in DECISIONS:
        text = path.read_text()
        missing = [s for s in DECISION_SECTIONS if s not in text]
        assert missing == [], f"{path.name} lacks {missing}"


def test_committed_decision_records_are_never_modified():
    """Records are immutable: a later decision supersedes with a new file."""
    try:
        # Numbered records only: the README index grows with every new record.
        records = "docs/decisions/[0-9][0-9][0-9][0-9]-*.md"
        log = subprocess.run(["git", "log", "--diff-filter=MRD", "--name-only", "--format=", "--", records],
                             cwd=ROOT, capture_output=True, text=True, check=True).stdout
        dirty = subprocess.run(["git", "diff", "--diff-filter=MRD", "--name-only", "HEAD", "--", records],
                               cwd=ROOT, capture_output=True, text=True, check=True).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        pytest.skip("not a git checkout")
    assert log.split() == [], f"committed decision records were changed: {log.split()}"
    assert dirty.split() == [], f"uncommitted edits to committed decision records: {dirty.split()}"


@pytest.mark.parametrize("kind", ADAPTERS)
def test_every_adapter_implements_its_interface(kind):
    protocol, adapters = ADAPTERS[kind]
    folders = {p.name for p in (ROOT / "adapters" / kind).iterdir() if p.is_dir() and not p.name.startswith("_")}
    assert folders == set(adapters), f"unregistered or missing adapter folders: {folders ^ set(adapters)}"
    for folder, class_name in adapters.items():
        module = __import__(f"adapters.{kind}.{folder}.adapter", fromlist=[class_name])
        cls = getattr(module, class_name)
        missing = protocol_members(protocol) - set(dir(cls))
        assert missing == set(), f"{class_name} lacks {missing}"


def test_every_adapter_has_a_decision_record():
    text = "\n".join(p.read_text() for p in DECISIONS)
    for kind, (_, adapters) in ADAPTERS.items():
        for folder in adapters:
            assert f"adapters/{kind}/{folder}" in text, f"adapters/{kind}/{folder} has no decision record"
