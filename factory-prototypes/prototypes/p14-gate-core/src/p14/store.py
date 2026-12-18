"""The protected gate store and the gate-set version.

The store is a directory outside every product repository, holding the gate policy, the G1
tool configurations and the per-repository test commands. Cells that read it (gate cells)
get it mounted read-only; agent cells never see it. Its owner is Z1.

The gate-set version is one hash over the store's files and the gate runner's own code, so a
change to either invalidates every earlier gate result (the third key of a result).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import sys
from functools import lru_cache
from dataclasses import dataclass
from pathlib import Path

from adapters.environment.codes import ALLOWLIST_ENTRY_NOT_VALID, allowlist_problems
from factory.test_command import TestCommand
from factory.test_limits import TestLimits
from p14.gitutil import git
from p14.policy import Policy, ShadowRules

PACKAGE_DIR = Path(__file__).resolve().parent
ROOT = PACKAGE_DIR.parents[3]
P15_DIR = ROOT / "prototypes" / "p15-test-integrity" / "src" / "p15"
# Everything G0 and the gates read: the runner's modules (P14's and P15's), the adapters, the in-cell runner, the
# harnesses and the gate image's recipe, and the shared code that G0 imports for its rules (0013's agent-configuration
# list, the test command's shape; 0035). The tool locks are in the store, so they are in the version already.
RUNNER_FILES = (*sorted(PACKAGE_DIR.glob("*.py")), *sorted(P15_DIR.glob("*.py")),
                *[p for kind in ("static_analysis", "test_runner", "mutation", "environment", "remote")
                  for p in sorted((ROOT / "adapters" / kind).rglob("*.py"))],
                ROOT / "shared" / "factory" / "workspace_handoff.py", ROOT / "shared" / "factory" / "test_command.py",
                *[p for p in sorted((ROOT / "shared" / "gate").rglob("*")) if p.is_file() and "__pycache__" not in p.parts],
                # The isolation the gate cells and the test command rely on: mounts, no network, timeouts, cleanup (0040).
                ROOT / "adapters" / "sandbox" / "interface.py", ROOT / "adapters" / "sandbox" / "bounded.py",
                *sorted((ROOT / "adapters" / "sandbox").glob("*/adapter.py")))
SOURCE_STORE = PACKAGE_DIR.parent.parent / "gate-store"
POLICY_FILE = "policy.json"
REPOSITORIES_FILE = "repositories.json"
NETWORK_EXCEPTIONS_FILE = "network-exceptions.json"  # 0057: dated per-repository exceptions for networked tests
RUFF_CONFIG = "tools/ruff.toml"
MYPY_CONFIG = "tools/mypy.ini"


@lru_cache(maxsize=1)
def host_tools() -> dict[str, str]:
    """What the host contributes to a verdict besides the runner's code (0035): `git apply` is G0's parser, and the
    interpreter's own list of standard library names is the shadow list's source (0034)."""
    names = hashlib.sha256("\n".join(sorted(sys.stdlib_module_names)).encode()).hexdigest()
    return {"git": git(["--version"]).stdout.decode().strip(), "python": ".".join(map(str, sys.version_info[:3])),
            "stdlib-module-names": names}


def tree_digest(files: dict[str, bytes]) -> str:
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode() + b"\0" + hashlib.sha256(files[name]).digest())
    return digest.hexdigest()


@dataclass(frozen=True)
class GateStore:
    root: Path

    @classmethod
    def install(cls, source: Path, destination: Path) -> "GateStore":
        """Copy the source store to its place and make it read-only (0444 files, 0555 directories).
        The agent's cell never mounts it, and a gate cell mounts it read-only."""
        if destination.exists():
            for path in [destination, *destination.rglob("*")]:
                path.chmod(0o755 if path.is_dir() else 0o644)
            shutil.rmtree(destination)
        shutil.copytree(source, destination)
        for path in sorted(destination.rglob("*"), reverse=True):
            path.chmod(0o555 if path.is_dir() else 0o444)
        destination.chmod(0o555)
        store = cls(destination)
        store.check_allowlists()
        return store

    def check_allowlists(self) -> None:
        """0056 point 4: a store whose allowlists hold a wildcard that is not a whole scope is refused when loaded."""
        lists = [self.allowlist(name) for name in json.loads((self.root / REPOSITORIES_FILE).read_text())]
        lists += [frozenset(entry["allowlist"]) for entry in self.policy.data.get("tools", {}).values()]
        problems = sorted({p for entries in lists for p in allowlist_problems(entries)})
        if problems:
            raise ValueError(f"{ALLOWLIST_ENTRY_NOT_VALID}: {', '.join(problems)}")

    def files(self) -> dict[str, bytes]:
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in sorted(self.root.rglob("*"))
                if p.is_file() and not p.is_symlink()}

    def read_only(self) -> bool:
        return all(not (os.lstat(p).st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
                   for p in [self.root, *self.root.rglob("*")])

    @property
    def policy(self) -> Policy:
        return Policy(json.loads((self.root / POLICY_FILE).read_text()))

    def test_command(self, repository: str) -> TestCommand:
        repositories = json.loads((self.root / REPOSITORIES_FILE).read_text())
        return TestCommand.from_json(repositories[repository]["test_command"])

    def test_limits(self) -> TestLimits:
        """The run cap and the review trigger of the uncounted test-runner path (0036)."""
        return TestLimits.from_json(self.policy.data["test_runner"])

    def repository(self, name: str) -> dict:
        return json.loads((self.root / REPOSITORIES_FILE).read_text())[name]

    def ecosystem(self, repository: str) -> str:
        return self.repository(repository)["ecosystem"]

    def allowlist(self, repository: str) -> frozenset[str]:
        """The packages this repository's lock may name (0044)."""
        return frozenset(self.repository(repository).get("allowlist", []))

    def network_exceptions(self, repository: str) -> list[dict]:
        """The operator's entries excusing networked tests of a repository (0057). G2 checks them against the base."""
        path = self.root / NETWORK_EXCEPTIONS_FILE
        if not path.is_file():
            return []
        return list(json.loads(path.read_text()).get("repositories", {}).get(repository, []))

    def tools(self, ecosystem: str) -> tuple[str, str, frozenset[str]]:
        """(lock text, manifest text, allowlist) of the factory's own tools for an ecosystem (0044)."""
        entry = self.policy.data["tools"][ecosystem]
        manifest = (self.root / entry["manifest"]).read_text() if entry.get("manifest") else ""
        return (self.root / entry["lock"]).read_text(), manifest, frozenset(entry["allowlist"])

    def shadow_rules(self, repository: str, installed: tuple[str, ...] = ()) -> ShadowRules:
        """The names no candidate may define where an import would find them (0034, 0043). `installed` are the module
        names of the repository's own environment (0044)."""
        entry = self.repository(repository)
        command = TestCommand.from_json(entry["test_command"])
        return ShadowRules.derive(self.policy.data["import_shadowing"], command.argv, tuple(entry.get("import_roots", [""])),
                                  installed, entry["ecosystem"])

    def test_commands(self) -> dict[str, TestCommand]:
        repositories = json.loads((self.root / REPOSITORIES_FILE).read_text())
        return {name: TestCommand.from_json(r["test_command"]) for name, r in repositories.items()}

    def gate_set_version(self) -> str:
        """sha256 over the store's files, the runner's code (RUNNER_FILES) and the host tools it relies on (host_tools)."""
        runner = {p.relative_to(ROOT).as_posix(): p.read_bytes() for p in RUNNER_FILES if p.is_file()}
        digest = hashlib.sha256()
        digest.update(b"factory-gate-set-v2\0store\0" + tree_digest(self.files()).encode())
        digest.update(b"\0runner\0" + tree_digest(runner).encode())
        digest.update(b"\0host\0" + json.dumps(host_tools(), sort_keys=True).encode())
        return digest.hexdigest()
