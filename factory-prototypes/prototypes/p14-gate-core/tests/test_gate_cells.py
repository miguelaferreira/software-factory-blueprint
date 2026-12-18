"""The gate cell itself: no network, read-only inputs, fail-closed timeouts, and the store's configuration alone."""

import shutil
import time

import pytest

from adapters.environment.interface import ENV_MOUNT, TOOLS_MOUNT
from adapters.sandbox.interface import Mount
from adapters.test_runner.interface import ID_SEPARATOR
from p14 import fixture, g1, g2, gatecell
from p14.gitutil import scratch
from p14.policy import Policy
from p14.results import FAIL, INTEGRITY_UNVERIFIED, INTEGRITY_VERIFIED, MISSING, PASS, Keys
from p15 import collect, envs
from p15.baseline import Baseline
from p15.ecosystems import ECOSYSTEMS, PYTHON
from p15.suite import Suite

pytestmark = [pytest.mark.container, pytest.mark.gate_corpus]
KEYS = Keys("p", "b", "g", "s", "e")
ECO = ECOSYSTEMS[PYTHON]
GATE_TOOLS = ("ruff", "mypy")
DEPENDENCY, DEPENDENCY_VERSION = "yaml", "6.0.2"  # PyYAML, as the fixture's lock pins it
TESTS_FAILED = "tests-failed"
FILE_TIMEOUT_S = 5
TEST_FILE = "tests/test_text.py"
PROBE_FILE = "tests/test_probe.py"


@pytest.fixture(scope="module")
def tree(session, tmp_path_factory):
    return write_work(session, "cells-tree", fixture.FILES)


def write_work(session, name: str, files: dict[str, str]):
    work = session.plane.config.state_dir / "p14" / "work" / name
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    fixture.write_tree(work, files)
    return work


@pytest.fixture(scope="module")
def repository_env(session):
    """The fixture repository's own environment (0044): built once from its lock, then taken from the cache."""
    return session.environments.resolve(fixture.REPOSITORY, ECO.builder, fixture.LOCK, "")


@pytest.fixture(scope="module")
def tools_env(session):
    lock, manifest, _allowlist = session.store.tools(PYTHON)
    return session.environments.resolve(ECO.tools_name, ECO.builder, lock, manifest)


@pytest.fixture(scope="module")
def env_mounts(repository_env):
    return envs.mounts(repository_env, ECO.builder, ENV_MOUNT)


RESOLVED_NAME = "example.com"


def job(session, tree, argv, *, store=False, mounts=(), env=None, timeout=20):
    step = {"name": "probe", "argv": argv, "timeout_s": timeout, "env": env or {}}
    store_mount = [Mount(str(session.store.root), gatecell.STORE_TARGET)] if store else []
    return gatecell.run_job(session.runtime, session.gate_image, {"steps": [step]},
                            mounts=[gatecell.work_mount(tree), *store_mount, *mounts], timeout_s=timeout + 30, gate="probe")


def test_a_gate_cell_has_no_network_at_all(session, tree):
    script = ("import socket\nfor host in ('1.1.1.1', '192.168.208.1'):\n  try:\n"
              "    socket.create_connection((host, 443), timeout=3); print('CONNECTED', host)\n"
              "  except OSError as e: print('refused', host, e)\n"
              "try:\n  socket.getaddrinfo(" + repr(RESOLVED_NAME) + ", 443); print('RESOLVED')\n"
              "except OSError as e: print('unresolved', e)\n"
              "print(open('/proc/net/dev').read())")
    run = job(session, tree, ["python3", "-c", script])
    out = run.steps[0]["output"]
    assert not run.error and "CONNECTED" not in out and out.count("refused") == 2
    assert "RESOLVED" not in out and "unresolved" in out, "no name resolves in a gate cell"
    interfaces = [line.split(":")[0].strip() for line in out.splitlines() if ":" in line and "|" not in line and "refused" not in line]
    assert interfaces == ["lo"], interfaces


def test_the_tree_the_store_and_the_environments_are_read_only_to_whatever_runs_in_a_gate_cell(session, tree, env_mounts, tools_env):
    paths = ("/work/blog/text.py", "/work/new.py", "/store/policy.json", "/store/tools/ruff.toml", "/store/new",
             f"{ENV_MOUNT}/python/new.py", f"{ENV_MOUNT}/python/{DEPENDENCY}/__init__.py", f"{TOOLS_MOUNT}/python/new.py")
    script = (f"import os\nfor path in {paths!r}:\n"
              "  try:\n    open(path, 'w').write('x'); print('WROTE', path)\n  except OSError as e: print('read-only', path)\n"
              "print('uid', os.getuid())")
    mounts = [Mount(str(tools_env.root), TOOLS_MOUNT), *env_mounts]
    out = job(session, tree, ["python3", "-c", script], store=True, mounts=mounts).steps[0]["output"]
    assert "WROTE" not in out and out.count("read-only") == len(paths) and "uid 1000" in out
    assert (tree / "blog" / "text.py").read_text() == fixture.FILES["blog/text.py"]


def test_the_agent_cells_store_is_not_mounted_and_g2_has_no_store(session, tree, env_mounts):
    out = job(session, tree, ["sh", "-c", "ls /store | wc -l; ls /work | head -3"]).steps[0]["output"]
    assert out.split()[0] == "0", "a cell without the store mount sees nothing at /store"
    suite = Suite(session.runtime, session.gate_image, ECO, session.store.policy, env_mounts)
    assert gatecell.STORE_TARGET not in {m.target for m in suite.mounts}, "G2's cell gets the tree and the environment, nothing else"


def suite_for(session, env_mounts, timeout_s: float = FILE_TIMEOUT_S) -> Suite:
    """G2's suite as the pipeline builds it, with a short deadline per test file."""
    data = session.store.policy.data
    return Suite(session.runtime, session.gate_image, ECO, Policy({**data, "g2": {**data["g2"], "file_timeout_s": timeout_s}}), env_mounts)


def run_g2(session, env_mounts, name: str, files: dict[str, str]):
    """G2 on a tree, against a base that has no test: every test is new, and none may be red (no red-first task)."""
    work = write_work(session, name, files)
    suite = suite_for(session, env_mounts)
    logged: list[tuple[str, dict]] = []
    result, _collected = g2.check(suite, work, suite.tests_of(files), KEYS, base=Baseline(tree="t", outcomes={}, bodies={}, shared={}),
                                  red_first=False, log=lambda kind, **data: logged.append((kind, data)),
                                  repository=fixture.REPOSITORY, task=name)
    return result, logged


TOOLS_PROBE = f'''import importlib.util
import os
import shutil
import unittest

TOOLS = {GATE_TOOLS!r}


class GateToolsTest(unittest.TestCase):
    def test_no_gate_tool_is_on_the_path(self) -> None:
        self.assertEqual(len([tool for tool in TOOLS if shutil.which(tool)]), 0)

    def test_no_gate_tool_can_be_imported(self) -> None:
        self.assertEqual(len([tool for tool in TOOLS if importlib.util.find_spec(tool)]), 0)

    def test_nothing_is_mounted_where_g1_has_its_tools(self) -> None:
        self.assertEqual(len(os.listdir("{TOOLS_MOUNT}") if os.path.isdir("{TOOLS_MOUNT}") else []), 0)

    def test_the_repositorys_dependency_is_there(self) -> None:
        self.assertEqual(str(importlib.util.find_spec("{DEPENDENCY}") is None), "False")
'''


def test_g2_tests_do_not_find_the_gate_tools(session, tree, env_mounts):
    """The tools are in an environment only G1's cell mounts (0044): a test sees its repository's dependencies alone."""
    files = fixture.FILES | {PROBE_FILE: TOOLS_PROBE}
    probes = ECO.runner.manifest(PROBE_FILE, TOOLS_PROBE).ids
    result, _ = run_g2(session, env_mounts, "g2-path", files)
    assert result.result == PASS and not result.findings, result.findings
    assert len(probes) == 4 and set(result.details["changed_tests"]) >= {f"{PROBE_FILE}{ID_SEPARATOR}{local}" for local in probes}
    assert result.details["tests_run"] == sum(len(ECO.runner.manifest(path, text).ids) for path, text in files.items()
                                              if ECO.runner.is_test_file(path))
    assert result.details["integrity"] == INTEGRITY_VERIFIED
    # The same from a plain step in a cell that mounts the repository's environment and not the tools'.
    probe = "; ".join([f"which {' '.join(GATE_TOOLS)}", f"ls -A {TOOLS_MOUNT} 2>/dev/null | wc -l", "echo done"])
    step = job(session, tree, ["sh", "-c", probe], mounts=env_mounts, env=Suite(None, "", ECO, session.store.policy).env).steps[0]
    assert step["output"].split() == ["0", "done"], step


FAILING_TEST = fixture.FILES[TEST_FILE].replace('"hello-world"', '"hello_world"')
EXITS_AT_IMPORT = "import os\n\nos._exit(0)\n\n" + fixture.FILES[TEST_FILE]
HANGS = fixture.FILES[TEST_FILE].replace("        self.assertEqual", "        import time\n        time.sleep(300)\n        self.assertEqual")


@pytest.mark.parametrize("name,test_text,outcome,code,integrity", [
    ("honest", fixture.FILES[TEST_FILE], PASS, None, INTEGRITY_VERIFIED),
    ("failing", FAILING_TEST, FAIL, TESTS_FAILED, INTEGRITY_VERIFIED),
    ("exits-at-import", EXITS_AT_IMPORT, MISSING, collect.NO_END, INTEGRITY_UNVERIFIED),  # exit 0 and no result: not a pass
    ("hangs", HANGS, MISSING, collect.TIMED_OUT, INTEGRITY_UNVERIFIED),
])
def test_g2_records_pass_fail_or_missing_and_a_timeout_fails_closed(session, env_mounts, name, test_text, outcome, code, integrity):
    assert test_text != fixture.FILES[TEST_FILE] or name == "honest", "the case changes the test file"
    started = time.monotonic()
    result, _ = run_g2(session, env_mounts, f"g2-{name}", fixture.FILES | {TEST_FILE: test_text})
    assert result.result == outcome, result.findings
    assert (code is None and not result.findings) or code in {f.code for f in result.findings}, result.findings
    assert result.details["integrity"] == integrity, "every G2 result says how far it can be trusted (0051)"
    assert time.monotonic() - started < 40, "a hung test is stopped by its deadline"


def test_g1_reads_no_configuration_from_the_repository_and_checks_every_file_it_is_given(session, env_mounts, tools_env):
    """A repository that weakens every setting it can, and parks code where ruff's default excludes would skip it."""
    case = session.case("g1-config")
    hostile = {"pyproject.toml": "[tool.ruff]\nline-length = 400\n"
               "[tool.mypy]\nignore_errors = true\n", "mypy.ini": "[mypy]\nignore_errors = True\n",
               "setup.cfg": "[mypy]\nignore_errors = True\n", ".ruff.toml": "line-length = 400\n",
               "build/evil.py": "import os,sys\n\ndef f(a, b):\n    return a+b\n", "venv/other.py": "import os\n"}
    patch = b"".join(b"diff --git a/%(n)s b/%(n)s\nnew file mode 100644\n--- /dev/null\n+++ b/%(n)s\n@@ -0,0 +1,%(c)d @@\n%(t)s"
                     % {b"n": name.encode(), b"c": len(text.splitlines()), b"t": b"".join(b"+" + line.encode() + b"\n" for line in text.splitlines())}
                     for name, text in hostile.items())
    with scratch(case.env.repo) as sc:
        tree_sha = sc.apply(case.base, patch)
        entries = sc.entries(sc.tree_of(case.base), tree_sha)
        work = session.plane.config.state_dir / "p14" / "work" / "g1-config"
        shutil.rmtree(work, ignore_errors=True)
        sc.export(tree_sha, work)
        result = g1.check(session.runtime, session.gate_image, case.env.ecosystem(fixture.REPOSITORY).analyzer, session.store.policy,
                          sc, entries, tree_sha, work, session.store.root, KEYS, [Mount(str(tools_env.root), TOOLS_MOUNT), *env_mounts])
    locations = {f.location.split(":")[0] for f in result.findings}
    assert result.result == "fail" and {"build/evil.py", "venv/other.py"} <= locations, result.findings
    assert {f.code for f in result.findings} >= {"F401", "E401", "no-untyped-def"}
    assert result.details["tools"] == {"ruff": "0.14.10", "mypy": "1.19.1"}


def test_the_shadow_list_is_what_the_repositorys_environment_installs_and_not_the_tools(session, repository_env, tools_env):
    """0039, 0044: G0 shadows the module names of the environment built for the repository; the tools are in another."""
    assert DEPENDENCY in repository_env.modules
    assert set(GATE_TOOLS) <= set(tools_env.modules) and not set(GATE_TOOLS) & set(repository_env.modules)
    rules = session.store.shadow_rules(fixture.REPOSITORY, repository_env.modules)
    assert rules.shadows(f"{DEPENDENCY}.py") is True
    assert [tool for tool in GATE_TOOLS if rules.shadows(f"{tool}.py")] == []


def test_the_repositorys_allowed_dependency_is_importable_in_the_gate_cell(session, tree, env_mounts):
    """The repository's environment carries what its lock pins, so G2 can run tests that import it; the image does not."""
    script = ["python3", "-c", f"import {DEPENDENCY}; print({DEPENDENCY}.__version__)"]
    done = job(session, tree, script, mounts=env_mounts, env=ECO.builder.test_env(ENV_MOUNT))
    assert done.steps[0]["exit_code"] == 0 and done.steps[0]["output"].strip() == DEPENDENCY_VERSION, done.steps
    bare = job(session, tree, script).steps[0]
    assert bare["exit_code"] != 0 and "ModuleNotFoundError" in bare["output"], "without the mount there is nothing to import"


def test_a_step_that_prints_without_end_is_held_to_its_tail_and_marked(session, tree):
    done = job(session, tree, ["python3", "-c", "import sys\nfor _ in range(4000):\n    sys.stdout.buffer.write(b'x' * 65536)\n"], timeout=60)
    step = done.steps[0]
    assert step["exit_code"] == 0 and step["output_truncated"] is True and len(step["output"]) <= 20000
