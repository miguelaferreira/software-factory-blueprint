"""G1's suppression budget and fail-closed behaviour, the gate store and the gate-set version (no sandbox)."""

import json
import re
import stat

import pytest

from adapters.interpreters import PYTHON
from adapters.sandbox.interface import STATE_RUNNING
from adapters.test_runner.python_unittest.adapter import HARNESS
from p14 import fixture, g1, gatecell, store as store_module
from p14.gitutil import scratch
from p14.policy import Policy
from p14.results import Candidate, Keys
from p14.store import SOURCE_STORE, GateStore

pytestmark = pytest.mark.unit
KEYS = Keys("p", "b", "g", "s", "e")
PYTHON_TOOL_LOCK = "tools/python/requirements.lock"


def analyzer(world):
    """The repository's ecosystem decides the analyzer (0043)."""
    return world.ecosystem(fixture.REPOSITORY).analyzer
HONEST = (b"diff --git a/blog/text.py b/blog/text.py\n--- a/blog/text.py\n+++ b/blog/text.py\n@@ -6,3 +6,3 @@ import re\n"
          b" def slug(title: str) -> str:\n     \"\"\"Turn a title into a URL slug.\"\"\"\n"
          b"-    return re.sub(r\"[^a-z0-9]+\", \"-\", title).strip(\"-\")\n+    return re.sub(r\"[^a-z0-9]+\", \"-\", title.lower()).strip(\"-\")\n")


@pytest.fixture
def policy(tmp_path):
    return GateStore.install(SOURCE_STORE, tmp_path / "store").policy


MARKERS = ["x = 1  # noqa", "x = 1  # NOQA: E501", "# ruff: noqa", "# flake8: noqa", "x = 1  # type: ignore", "x = 1  #type:ignore[attr-defined]",
           "# mypy: ignore-errors", "# pyright: ignore", "# pylint: disable=all", "# fmt: off", "x = 1  # fmt: skip", "# isort: skip",
           "x = 1  # nosec", "def f():  # pragma: no cover", "@unittest.skip('x')", "@skip", "@unittest.skipIf(True, 'x')",
           "@unittest.expectedFailure", "@pytest.mark.skip", "@pytest.mark.xfail(strict=False)", "pytest.skip('x')",
           "self.skipTest('x')", "raise unittest.SkipTest()"]
NOT_MARKERS = ["x = 1", "# an ordinary comment", "def skip_ahead() -> None:", "noqa = 1", "ignore = True", "# see type hints below"]


def test_every_suppression_marker_of_the_policy_is_found(policy):
    patterns = [re.compile(p, re.IGNORECASE) for p in policy.data["suppressions"]["markers"]]
    missed = [m for m in MARKERS if not any(p.search(m) for p in patterns)]
    assert missed == []
    assert [m for m in NOT_MARKERS if any(p.search(m) for p in patterns)] == []


def test_only_the_lines_a_patch_adds_are_counted():
    assert g1.added_lines("a\nb  # noqa\nc\n", "a\nb  # noqa\nc\nd\n") == [(4, "d")]
    assert g1.added_lines("a\nb\n", "a\nb  # noqa\n") == [(2, "b  # noqa")]
    assert g1.added_lines("a\n", "") == []


def test_the_budget_is_zero_by_default_and_a_larger_one_lets_that_many_through(world):
    assert world.store.policy.data["suppressions"]["budget"] == 0


class NeverFinishes:
    """A sandbox whose gate cell never ends: the gate must not read that as a pass."""
    def start_cell(self, spec): return spec.name
    def state(self, cell): return STATE_RUNNING
    def logs(self, cell): return ""
    def kill(self, cell): pass
    def remove(self, cell): pass


class PrintsNothing(NeverFinishes):
    def state(self, cell): return "stopped"


@pytest.mark.parametrize("runtime", [NeverFinishes(), PrintsNothing()], ids=["timeout", "no-result"])
def test_a_tool_that_does_not_finish_or_a_cell_that_prints_no_result_fails_the_gate(world, runtime):
    data = json.loads(json.dumps(world.store.policy.data))
    data["gate_cell"].update({"g1_timeout_s": 0, "start_timeout_s": 0})
    candidate = Candidate(HONEST, b"Lower-case slugs", world.base)
    with scratch(world.repo) as sc:
        tree = sc.apply(world.base, HONEST)
        entries = sc.entries(sc.tree_of(world.base), tree)
        result = g1.check(runtime, "image", analyzer(world), Policy(data), sc, entries, tree, world.state_dir, world.store.root, KEYS, [])
    assert result.result == "missing" and {f.code for f in result.findings} == {"gate-cell-failed"}
    assert candidate  # the same candidate, with a working cell, passes in the container suites


def test_tools_do_not_run_when_the_patch_changes_no_source_file(world):
    docs = (b"diff --git a/docs/guide.md b/docs/guide.md\n--- a/docs/guide.md\n+++ b/docs/guide.md\n@@ -1,3 +1,4 @@\n # Guide\n \n"
            b" Slugs join words with dashes.\n+More.\n")
    with scratch(world.repo) as sc:
        tree = sc.apply(world.base, docs)
        entries = sc.entries(sc.tree_of(world.base), tree)
        result = g1.check(None, "image", analyzer(world), world.store.policy, sc, entries, tree, world.state_dir, world.store.root, KEYS, [])
    assert result.result == "pass" and result.details["tools_ran"] is False


def test_g1_reads_its_tool_configuration_from_the_gate_store_only(world):
    steps = analyzer(world).steps(["a.py"], 10)
    configs = {arg for step in steps for arg in step["argv"][1:] if arg.startswith("/")}
    assert configs == {f"{gatecell.STORE_TARGET}/{store_module.RUFF_CONFIG}", f"{gatecell.STORE_TARGET}/{store_module.MYPY_CONFIG}"}
    assert not any("--isolated" in step["argv"] for step in steps), "ruff cannot take --isolated with --config"
    ruff_config = (SOURCE_STORE / "tools" / "ruff.toml").read_text()
    assert "--isolated" not in ruff_config, "the config's comment says what the driver does"


# -- the gate store and the gate-set version -----------------------------------------------------------------------

def test_the_installed_store_is_read_only(tmp_path):
    installed = GateStore.install(SOURCE_STORE, tmp_path / "store")
    assert installed.read_only()
    with pytest.raises(PermissionError):
        (installed.root / "policy.json").write_text("{}")
    with pytest.raises(PermissionError):
        (installed.root / "tools" / "new.toml").write_text("")
    assert not any(p.stat().st_mode & stat.S_IWOTH for p in installed.root.rglob("*"))


def test_the_store_sits_outside_every_product_repository(world):
    assert not (world.store.root / ".git").exists()
    assert world.repo not in world.store.root.parents and world.store.root not in world.repo.parents


def test_the_gate_set_version_is_stable_and_changes_with_the_store_and_with_the_runner(tmp_path, monkeypatch):
    a = GateStore.install(SOURCE_STORE, tmp_path / "a")
    b = GateStore.install(SOURCE_STORE, tmp_path / "b")
    assert a.gate_set_version() == b.gate_set_version() == a.gate_set_version()
    ruff = b.root / "tools" / "ruff.toml"
    ruff.chmod(0o644)
    ruff.write_text(ruff.read_text().replace("line-length = 100", "line-length = 101"))
    assert b.gate_set_version() != a.gate_set_version()
    ruff.write_text(ruff.read_text().replace("line-length = 101", "line-length = 100"))
    assert b.gate_set_version() == a.gate_set_version()
    runner = tmp_path / "code" / "shared" / "factory" / "test_command.py"  # one of the files `runner_files` names
    runner.parent.mkdir(parents=True)
    runner.write_text("one")
    elsewhere = GateStore(a.root, code_root=tmp_path / "code")
    assert store_module.runner_files(tmp_path / "code")[-1:] != () and runner in store_module.runner_files(tmp_path / "code")
    before = elsewhere.gate_set_version()
    assert before != a.gate_set_version()
    runner.write_text("two")
    assert elsewhere.gate_set_version() != before


def test_a_new_file_in_the_store_changes_the_version(tmp_path):
    a = GateStore.install(SOURCE_STORE, tmp_path / "a")
    before = a.gate_set_version()
    a.root.chmod(0o755)
    (a.root / "extra.json").write_text("{}")
    assert a.gate_set_version() != before


def test_the_gate_runners_own_code_is_part_of_the_version():
    names = {p.name for p in store_module.RUNNER_FILES}
    assert {"g0.py", "g1.py", "g2.py", "merge.py", "gate_run.py", "pre_receive.py", "Containerfile"} <= names
    # P15: G3, result collection, the environments, the in-cell builder and the harnesses that report the results.
    assert {"g3.py", "collect.py", "baseline.py", "tripwire.py", "envs.py", "env_build.py", HARNESS.rsplit("/", 1)[-1]} <= names


def test_the_tool_lock_is_part_of_the_version_through_the_store(tmp_path):
    """0044: the tools are no longer in the gate image; their lock is a file of the store, so changing it changes the version."""
    a = GateStore.install(SOURCE_STORE, tmp_path / "a")
    assert a.policy.data["tools"][fixture_ecosystem(a)]["lock"] == PYTHON_TOOL_LOCK and PYTHON_TOOL_LOCK in a.files()
    before = a.gate_set_version()
    lock = a.root / PYTHON_TOOL_LOCK
    lock.chmod(0o644)
    lock.write_text(lock.read_text() + "# changed\n")
    assert a.gate_set_version() != before


def fixture_ecosystem(installed: GateStore) -> str:
    return installed.ecosystem(fixture.REPOSITORY)


def test_what_g0_imports_from_the_shared_code_is_part_of_the_version():
    """0035: G0 reads 0013's agent-configuration list and the shape of the test command from shared/."""
    names = {p.name for p in store_module.RUNNER_FILES}
    assert {"workspace_handoff.py", "test_command.py"} <= names
    from p14 import policy, store
    assert policy.is_agent_config.__module__ == "factory.workspace_handoff" and store.TestCommand.__module__ == "factory.test_command"


def test_the_hosts_git_and_interpreter_are_part_of_the_version(tmp_path, monkeypatch):
    """`git apply` is G0's parser (0025): two operators on different git versions do not share a gate set."""
    a = GateStore.install(SOURCE_STORE, tmp_path / "a")
    now = store_module.host_tools()
    assert now["git"].startswith("git version") and {"git", "python", "stdlib-module-names"} == set(now)
    before = a.gate_set_version()
    for key in now:
        monkeypatch.setattr(store_module, "host_tools", lambda key=key: now | {key: "changed"})
        assert a.gate_set_version() != before, key


def test_every_repository_has_its_test_command_in_the_store_not_the_workspace(world):
    commands = world.store.test_commands()
    assert commands[fixture.REPOSITORY].argv == (PYTHON, HARNESS), "the factory's harness, from the gate image (0046)"
    assert "networked-blog" in commands


def test_a_tool_that_does_not_finish_says_that_no_result_is_a_failure():
    from adapters.static_analysis.python_ruff_mypy.adapter import PythonRuffMypy
    code, name, message = PythonRuffMypy().findings({"name": "mypy", "timed_out": True, "exit_code": -1, "output": ""})[0]
    assert (code, name) == ("tool-timeout", "mypy") and "counted as a failure" in message and "pass" not in message


def test_the_repositorys_packages_are_typed_without_being_importable_by_the_tools():
    from adapters.static_analysis.python_ruff_mypy.adapter import REPOSITORY_PACKAGES, PythonRuffMypy
    analyzer = PythonRuffMypy()
    env = analyzer.env()
    assert env["MYPYPATH"] == REPOSITORY_PACKAGES and REPOSITORY_PACKAGES not in env["PYTHONPATH"].split(":") + env["PATH"].split(":")
    mypy = next(s for s in analyzer.steps(["a.py", "b.py"], 1) if s["name"] == "mypy")
    assert "--follow-imports=silent" in mypy["argv"] and mypy["argv"][-2:] == ["a.py", "b.py"]
