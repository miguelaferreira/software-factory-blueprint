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

from adapters.advisory_feed.interface import AdvisoryFeed
from adapters.agent.interface import AgentHarness
from adapters.remote.interface import GitRemote
from adapters.sandbox.interface import SandboxRuntime
from adapters.static_analysis.interface import StaticAnalyzer
from adapters.test_runner.interface import TestRunner
from adapters.mutation.interface import Mutator
from adapters.environment.interface import EnvironmentBuilder
from adapters.presence.interface import PresenceKey
from adapters.state.interface import StateRepository
from adapters.notifier.interface import Notifier
from adapters.work_state.interface import WorkRepository
from adapters.registry.interface import RegistryFormat

ROOT = Path(__file__).resolve().parents[1]
PROTOTYPES = sorted(p for p in (ROOT / "prototypes").iterdir() if p.is_dir())
DECISIONS = sorted((ROOT / "docs" / "decisions").glob("[0-9][0-9][0-9][0-9]-*.md"))
DECISION_SECTIONS = ("## Status", "## Context", "## Options considered", "## Decision", "## Consequences",
                     "## Re-evaluate when")
ADAPTERS = {
    "sandbox": (SandboxRuntime, {"apple_container": "AppleContainerRuntime", "podman": "PodmanRuntime"}),
    "agent": (AgentHarness, {"claude_code": "ClaudeCodeAgent", "hostile_stub": "HostileStubAgent",
                                  "opencode": "OpenCodeAgent"}),
    "static_analysis": (StaticAnalyzer, {"python_ruff_mypy": "PythonRuffMypy", "typescript_tsc_biome": "TypeScriptTscBiome"}),
    "remote": (GitRemote, {"local_bare": "LocalBare"}),
    "test_runner": (TestRunner, {"python_unittest": "PythonUnittest", "node_test": "NodeTest"}),
    "mutation": (Mutator, {"python_ast": "PythonAstMutator", "typescript_tokens": "TypeScriptTokenMutator"}),
    "environment": (EnvironmentBuilder, {"python_pip": "PythonPip", "node_npm": "NodeNpm"}),
    "state": (StateRepository, {"local_bare": "LocalBareState"}),
    "presence": (PresenceKey, {"secure_enclave": "SecureEnclaveKey", "fido2": "Fido2Key"}),
    "work_state": (WorkRepository, {"local_bare": "LocalBareWork"}),
    "registry": (RegistryFormat, {"npm": "NpmRegistry", "pypi": "PypiRegistry"}),
    "advisory_feed": (AdvisoryFeed, {"osv": "OsvFeed"}),
    "notifier": (Notifier, {"macos_notification": "MacOsNotification", "work_inbox": "WorkInbox"}),
}
# Edits to committed records that are already pushed and can't be undone
# without rewriting shared history. Each one is a mistake, kept visible here.
# 325fa11 appended OpenCode's results to 0015 after 0015 was committed.
# 54878fd gave 0099 the two section headings it was pushed without (the layout test was not run before the push).
# 70aad34 is not a mistake: it renumbered P18's records 0064 to 0083 as 0089 to 0108 when main (P10) was merged in,
# because both branches had numbered from 0064. Only the numbers changed, in names, titles and references.
# 76a26ef is not a mistake either: it renumbered P11's records 0150 to 0166 as 0120 to 0136 when main (P20) was
# merged in, closing the gap P11 had reserved for P20. Only the numbers changed, in names, titles and references.
KNOWN_RECORD_EDITS = {
    "325fa11f126c15b388f479140d201b1d46c2010e745e3be6f0e28ec70652e67a",
    "54878fd7019f6f50452b843445f785bcaad7b5d2ff1e68b28f17fffe755ae33a",
    "70aad3432aa35f722e87bff272c00f0aaa8ab13ff194fc0288dd01a74c306b3f",
    "76a26ef5da9355767393029574192d8bb5edd64f395f813612b7a716eed59b95",
}
COMMIT_MARK = "commit:"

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
    missing = set(range(1, max(numbers) + 1)) - set(numbers)
    assert len(numbers) == len(set(numbers)) and missing <= reserved_record_numbers(), (
        f"decision records must be numbered without gaps, except a range the README declares: {sorted(missing)}")
    for path in DECISIONS:
        text = path.read_text()
        missing = [s for s in DECISION_SECTIONS if s not in text]
        assert missing == [], f"{path.name} lacks {missing}"


def test_committed_decision_records_are_never_modified():
    """Records are immutable: a later decision supersedes with a new file."""
    try:
        # Numbered records only: the README index grows with every new record.
        records = "docs/decisions/[0-9][0-9][0-9][0-9]-*.md"
        log = subprocess.run(["git", "log", "--diff-filter=MRD", "--name-only", f"--format={COMMIT_MARK}%H",
                              "--", records], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        dirty = subprocess.run(["git", "diff", "--diff-filter=MRD", "--name-only", "HEAD", "--", records],
                               cwd=ROOT, capture_output=True, text=True, check=True).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        pytest.skip("not a git checkout")
    changed, commit = [], ""
    for line in log.split():
        if line.startswith(COMMIT_MARK):
            commit = line[len(COMMIT_MARK):]
        elif commit not in KNOWN_RECORD_EDITS:
            changed.append(f"{commit[:7]} {line}")
    assert changed == [], f"committed decision records were changed: {changed}"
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


# P11: a block of its own. While two prototypes are open on two branches, one of them numbers its records after a
# gap left for the other (docs/decisions/README.md says which). The no-gap test accepts missing numbers inside that
# declared range and nowhere else.
RESERVED_LINE = re.compile(r"^Reserved for an open branch: (\d{4}) to (\d{4})\b", re.MULTILINE)


def reserved_record_numbers() -> set[int]:
    """The record numbers the decisions README declares as left for a branch that is still open."""
    text = (ROOT / "docs" / "decisions" / "README.md").read_text()
    return {n for first, last in RESERVED_LINE.findall(text) for n in range(int(first), int(last) + 1)}
