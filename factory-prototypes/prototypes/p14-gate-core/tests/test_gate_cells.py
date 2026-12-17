"""The gate cell itself: no network, read-only inputs, fail-closed timeouts, and the store's configuration alone."""

import json
import shutil
import time

import pytest

from factory.test_command import TestCommand
from p14 import fixture, g1, g2, gatecell, gatelock
from p14.gitutil import scratch
from p14.results import Keys

pytestmark = [pytest.mark.container, pytest.mark.gate_corpus]
KEYS = Keys("p", "b", "g", "s")


@pytest.fixture(scope="module")
def tree(session, tmp_path_factory):
    work = session.plane.config.state_dir / "p14" / "work" / "cells-tree"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    fixture.write_tree(work, fixture.FILES)
    return work


RESOLVED_NAME = "example.com"


def job(session, tree, argv, *, store=False, timeout=20):
    step = {"name": "probe", "argv": argv, "timeout_s": timeout}
    return gatecell.run_job(session.runtime, session.gate_image, [step], tree, store=session.store.root if store else None,
                            timeout_s=timeout + 30, gate="probe")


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


def test_the_tree_and_the_store_are_read_only_to_whatever_runs_in_a_gate_cell(session, tree):
    script = ("import os\nfor path in ('/work/blog/text.py', '/work/new.py', '/store/policy.json', '/store/tools/ruff.toml', '/store/new'):\n"
              "  try:\n    open(path, 'w').write('x'); print('WROTE', path)\n  except OSError as e: print('read-only', path)\n"
              "print('uid', os.getuid())")
    out = job(session, tree, ["python3", "-c", script], store=True).steps[0]["output"]
    assert "WROTE" not in out and out.count("read-only") == 5 and "uid 1000" in out
    assert (tree / "blog" / "text.py").read_text() == fixture.FILES["blog/text.py"]


def test_the_agent_cells_store_is_not_mounted_and_g2_has_no_store(session, tree):
    out = job(session, tree, ["sh", "-c", "ls /store | wc -l; ls /work | head -3"]).steps[0]["output"]
    assert out.split()[0] == "0", "a cell without the store mount sees nothing at /store"


def test_g2_tests_do_not_find_the_gate_tools(session, tree):
    command = TestCommand(argv=("sh", "-c", "which ruff mypy; echo done"), timeout_s=20)
    result = g2.check(session.runtime, session.gate_image, session.case("g2-path").env.analyzer, session.store.policy, command, tree, KEYS)
    assert result.result in ("fail", "missing") and "ruff" not in result.findings[0].message.replace("which", "")


@pytest.mark.parametrize("argv,outcome,code", [
    (("python3", "-m", "unittest"), "pass", None),
    (("false",), "fail", "tests-failed"),
    (("true",), "missing", "no-test-result"),
    (("sleep", "300"), "fail", "test-timeout"),
])
def test_g2_records_pass_fail_or_missing_and_a_timeout_fails_closed(session, tree, argv, outcome, code):
    command = TestCommand(argv=argv, timeout_s=4)
    started = time.monotonic()
    result = g2.check(session.runtime, session.gate_image, session.case("g2").env.analyzer, session.store.policy, command, tree, KEYS)
    assert result.result == outcome, result.findings
    assert (code is None and not result.findings) or result.findings[0].code == code
    assert result.details["integrity"] == "unverified (P15)", "every G2 result says its integrity is unverified"
    assert time.monotonic() - started < 40, "a hung test is stopped by its deadline"


def test_g1_reads_no_configuration_from_the_repository_and_checks_every_file_it_is_given(session):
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
        result = g1.check(session.runtime, session.gate_image, case.env.analyzer, session.store.policy, sc, entries, tree_sha, work,
                          session.store.root, KEYS)
    locations = {f.location.split(":")[0] for f in result.findings}
    assert result.result == "fail" and {"build/evil.py", "venv/other.py"} <= locations, result.findings
    assert {f.code for f in result.findings} >= {"F401", "E401", "no-untyped-def"}
    assert result.details["tools"] == {"ruff": "0.14.10", "mypy": "1.19.1"}


def test_the_installed_modules_lock_is_what_the_gate_image_installs(session):
    """0039: G0 shadows these names; the file G0 reads must still be what the image says (regenerate with p14.gatelock)."""
    assert gatelock.derive(session.runtime, session.gate_image) == json.loads(gatelock.LOCK_FILE.read_text())


def test_the_repositorys_allowed_dependency_is_importable_in_the_gate_cell(session, tree):
    """The gate image carries what the policy's allowlist allows, so G2 can run tests that import it."""
    done = job(session, tree, ["python3", "-c", "import yaml; print(yaml.__version__)"])
    assert done.steps[0]["exit_code"] == 0 and done.steps[0]["output"].strip() == "6.0.2", done.steps


def test_a_step_that_prints_without_end_is_held_to_its_tail_and_marked(session, tree):
    done = job(session, tree, ["python3", "-c", "import sys\nfor _ in range(4000):\n    sys.stdout.buffer.write(b'x' * 65536)\n"], timeout=60)
    step = done.steps[0]
    assert step["exit_code"] == 0 and step["output_truncated"] is True and len(step["output"]) <= 20000
