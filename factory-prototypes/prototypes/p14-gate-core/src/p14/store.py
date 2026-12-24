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
from p18 import release

PACKAGE_DIR = Path(__file__).resolve().parent
ROOT = PACKAGE_DIR.parents[3]
P14_SRC, P15_SRC, P18_SRC, P12_SRC = (Path("prototypes") / name / "src" / package for name, package in
                             (("p14-gate-core", "p14"), ("p15-test-integrity", "p15"), ("p18-confirmation-flow", "p18"), ("p12-package-path", "p12")))


def runner_files(code_root: Path = ROOT) -> tuple[Path, ...]:
    """Everything G0 and the gates read: the runner's modules (P14's and P15's), the confirmation verifier and the
    state reader the runner starts with (P18, 0094), the adapters, both hooks, the in-cell runner, the harnesses and the
    gate image's recipe, and the shared code that G0 imports for its rules (0013's agent-configuration list, the test
    command's shape; 0035), and P12's catalogue, admission rules and mirror, whose verdicts G0 takes (0145). The tool locks are in the store, so they are in the version already."""
    return (*sorted((code_root / P14_SRC).glob("*.py")), *sorted((code_root / P15_SRC).glob("*.py")),
            *sorted((code_root / P18_SRC).glob("*.py")),
            *sorted(p for p in (code_root / P12_SRC).glob("*") if p.suffix in (".py", ".json")),
            *[p for kind in ("static_analysis", "test_runner", "mutation", "environment", "remote", "state", "presence", "registry")
              for p in sorted((code_root / "adapters" / kind).rglob("*.py"))],
            code_root / "shared" / "factory" / "workspace_handoff.py", code_root / "shared" / "factory" / "test_command.py",
            *[p for p in sorted((code_root / "shared" / "gate").rglob("*")) if p.is_file() and "__pycache__" not in p.parts],
            # The isolation the gate cells and the test command rely on: mounts, no network, timeouts, cleanup (0040).
            code_root / "adapters" / "sandbox" / "interface.py", code_root / "adapters" / "sandbox" / "bounded.py",
            *sorted((code_root / "adapters" / "sandbox").glob("*/adapter.py")))


RUNNER_FILES = runner_files()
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
    code_root: Path = ROOT  # where the runner's code is read from when the gate-set version is computed

    @classmethod
    def install(cls, source: Path, destination: Path) -> "GateStore":
        """Copy a source store to a place and make it read-only. Not how a real gate run gets its store since P18
        (0094): that is `install_files`, from a confirmed release. This stays for host-only tests of the store's rules,
        whose stores are never behind a protected remote."""
        files = {p.relative_to(source).as_posix(): p.read_bytes() for p in sorted(source.rglob("*")) if p.is_file()}
        return cls.install_files(files, destination)

    @classmethod
    def install_files(cls, files: dict[str, bytes], destination: Path, code_root: Path = ROOT) -> "GateStore":
        """Write exactly these files as the store and make it read-only (0444 files, 0555 directories). The agent's
        cell never mounts it, and a gate cell mounts it read-only."""
        if destination.exists():
            for path in [destination, *destination.rglob("*")]:
                path.chmod(0o755 if path.is_dir() else 0o644)
            shutil.rmtree(destination)
        destination.mkdir(parents=True)
        root = destination.resolve()
        for name, data in files.items():
            target = destination / name
            if root not in target.resolve().parents:
                raise ValueError(f"path {name!r} leaves the store")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        for path in sorted(destination.rglob("*"), reverse=True):
            path.chmod(0o555 if path.is_dir() else 0o444)
        destination.chmod(0o555)
        store = cls(destination, code_root)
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

    def runner_code(self) -> dict[str, bytes]:
        return {p.relative_to(self.code_root).as_posix(): p.read_bytes() for p in runner_files(self.code_root) if p.is_file()}

    def gate_set_version(self) -> str:
        """sha256 over the store's files, the runner's code (`runner_files`) and the host tools it relies on (host_tools).
        The formula lives in `p18.release`, so a hook can compute it from a release tree (0089)."""
        hashes = {release.STORE + name: hashlib.sha256(data).hexdigest() for name, data in self.files().items()}
        hashes |= {release.RUNNER + name: hashlib.sha256(data).hexdigest() for name, data in self.runner_code().items()}
        return release.gate_set_version(hashes, host_tools_bytes())


def host_tools_bytes() -> bytes:
    """`host-tools.json` of a release tree: exactly the bytes the gate-set version has hashed since 0035."""
    return json.dumps(host_tools(), sort_keys=True).encode()
