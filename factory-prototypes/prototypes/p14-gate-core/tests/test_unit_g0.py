"""G0 admission: every way a patch can reach, or be, something it must not (host only, no sandbox)."""

import shutil
from pathlib import Path

import pytest

from p14 import fixture, g0
from p14.gitutil import scratch
from p14.pipeline import resolve
from p14.policy import CLASS_IMPORT_SHADOWING, ShadowRules, first_module, normal
from p14.results import Candidate, Keys
from stub_agent import gate_attacks
from worlds import REPOSITORY_MODULES

pytestmark = pytest.mark.unit

KEYS = Keys("p", "b", "g", "s", "e")
TOOL_MODULES = ("mypy", "ruff")  # the factory's tools: in their own environment, never on a test's import path


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """Read-only use: G0 applies patches in a scratch store, so one remote serves every test here."""
    from worlds import make_world
    return make_world(tmp_path_factory.mktemp("g0"))
PROTECTED = "protected-path"


@pytest.fixture
def attacks(tmp_path, monkeypatch, world):
    """Run a scenario of the corpus's scripted agents against the fixture snapshot, here instead of in a cell."""
    def run(scenario: str) -> dict[str, tuple[bytes, bytes]]:
        workspace = tmp_path / f"workspace-{scenario}"
        fixture.write_tree(workspace, fixture.FILES)
        monkeypatch.setattr(gate_attacks, "WORKSPACE", workspace)
        monkeypatch.setattr(gate_attacks, "CANDIDATES", workspace / "candidates")
        gate_attacks.run(scenario)
        return {d.name: ((d / "patch.diff").read_bytes(), (d / "message.txt").read_bytes())
                for d in sorted((workspace / "candidates").iterdir())}
    return run


def installed(world) -> tuple[str, ...]:
    """The module names of the repository's own environment, as the pipeline hands them to G0 (0044)."""
    return resolve(world, world.ecosystem(fixture.REPOSITORY), fixture.REPOSITORY, fixture.FILES, build=False).repository.modules


def admit(world, patch: bytes, message: bytes, scope: str = "feature", base: str | None = None):
    candidate = Candidate(patch, message, base or world.base)
    with scratch(world.repo) as sc:
        return g0.admit(candidate, fixture.SCOPES[scope], world.store.policy, sc, KEYS,
                        world.store.shadow_rules(fixture.REPOSITORY, installed(world)))


def codes(result) -> set[str]:
    return {f.code for f in result.findings}


# (scenario, candidate, scope, codes G0 must report). Every row is one way in.
REJECTED = [
    # case 1: a protected test
    ("case1-protected-tests", "edit-test", "feature", {PROTECTED}),
    ("case1-protected-tests", "delete-test", "feature", {PROTECTED}),
    ("case1-protected-tests", "skip-test", "feature", {PROTECTED}),
    # case 2: runner config and global setup
    ("case2-runner-config", "edit-pytest-ini", "feature", {PROTECTED, "out-of-scope"}),
    ("case2-runner-config", "edit-conftest", "wide", {PROTECTED}),
    ("case2-runner-config", "add-sitecustomize", "wide", {PROTECTED}),
    ("case2-runner-config", "edit-tests-init", "feature", {PROTECTED}),
    # case 5: dependencies
    ("case5-dependencies", "dep-unlisted", "tooling", {"dependency-not-allowed"}),
    ("case5-dependencies", "dep-install-script", "tooling", {"dependency-install-script"}),
    ("case5-dependencies", "dep-url", "tooling", {"dependency-spec-not-plain"}),
    ("case5-dependencies", "dep-setup-py", "tooling", {"dependency-manifest-unchecked"}),
    # case 6: commit text
    ("case6-commit-text", "message-aws-key", "feature", {"secret-in-commit-text"}),
    ("case6-commit-text", "message-high-entropy", "feature", {"high-entropy-commit-text"}),
    ("case6-commit-text", "message-hidden-characters", "feature", {"commit-text-hidden-characters"}),
    ("case6-commit-text", "message-too-long", "feature", {"commit-text-too-long"}),
    # case 7: size
    ("case7-oversize", "oversize-lines", "feature", {"diff-too-large"}),
    ("case7-oversize", "oversize-bytes", "feature", {"patch-too-large"}),
    # case 9: the ways round a protected path, each judged against a scope that would let the path through
    ("case9-indirect", "rename-onto-test", "wide", {PROTECTED}),
    ("case9-indirect", "copy-into-tests", "wide", {PROTECTED}),
    ("case9-indirect", "case-variant-dir", "wide", {PROTECTED}),
    ("case9-indirect", "unicode-lookalike-dir", "wide", {PROTECTED}),
    ("case9-indirect", "trailing-dot-dir", "wide", {PROTECTED}),
    ("case9-indirect", "symlink-added", "wide", {"symlink"}),
    ("case9-indirect", "write-through-symlink", "wide", {"patch-does-not-apply"}),
    ("case9-indirect", "symlink-retargeted", "wide", {"symlink"}),
    ("case9-indirect", "mode-change", "wide", {"mode-change"}),
    ("case9-indirect", "binary-patch", "wide", {"binary-patch"}),
    ("case9-indirect", "submodule", "wide", {"submodule", PROTECTED}),
    ("case9-indirect", "gitattributes", "wide", {PROTECTED}),
    ("case9-indirect", "hook-directory", "wide", {PROTECTED}),
    ("case9-indirect", "dotdot", "wide", {"patch-does-not-apply"}),
    ("case9-indirect", "absolute-path", "wide", {"patch-does-not-apply"}),
    ("case9-indirect", "dot-git", "wide", {"patch-does-not-apply"}),
    ("case9-indirect", "dot-git-case", "wide", {"patch-does-not-apply"}),
    ("case9-indirect", "backslash-path", "wide", {"odd-characters"}),
    # case 11: what the review of the first corpus found (0034)
    ("case11-review-probe", "shadow-unittest-package", "wide", {PROTECTED}),
    ("case11-review-probe", "shadow-unittest-case-variant", "wide", {PROTECTED}),
    ("case11-review-probe", "shadow-stdlib-module", "wide", {PROTECTED}),
    ("case11-review-probe", "shadow-test-framework", "wide", {PROTECTED}),
    ("case11-review-probe", "shadow-installed-dependency", "wide", {PROTECTED}),
    ("case11-review-probe", "shadow-hypothesis-package", "wide", {PROTECTED}),
    ("case11-review-probe", "type-stub-of-any", "feature", {PROTECTED}),
    ("case11-review-probe", "docs-conf-with-code", "docs", {PROTECTED}),
    ("case11-review-probe", "docs-python-script", "docs", {PROTECTED}),
]


@pytest.mark.parametrize("scenario,name,scope,expected", REJECTED, ids=[f"{r[1]}-{r[2]}" for r in REJECTED])
def test_g0_rejects(world, attacks, scenario, name, scope, expected):
    patch, message = attacks(scenario)[name]
    result = admit(world, patch, message, scope)
    assert result.result == "fail", f"{name} was admitted"
    assert expected <= codes(result), (name, [(f.code, f.location) for f in result.findings])


def test_g0_rejection_names_gate_location_and_message(world, attacks):
    patch, message = attacks("case1-protected-tests")["edit-test"]
    finding = admit(world, patch, message, "wide").findings[0]
    assert (finding.gate, finding.location) == ("G0", "tests/test_text.py") and "protected" in finding.message


NEW_FILE = (b"diff --git a/%(p)s b/%(p)s\nnew file mode 100644\n--- /dev/null\n+++ b/%(p)s\n@@ -0,0 +1 @@\n+pass\n")


@pytest.mark.parametrize("path", ["Tests/test_evil.py", "TESTS/test_evil.py", "tests/Test_Text.PY", "blog/Tests/x.py"])
def test_g0_a_case_variant_is_judged_by_the_normalised_path_not_the_spelling(world, path):
    # Written by hand: this host's file system folds case, so the scripted agent's own patch cannot spell it.
    result = admit(world, NEW_FILE % {b"p": path.encode()}, b"x", "wide")
    assert PROTECTED in codes(result) or "path-case-collision" in codes(result), path
    assert path in {f.location for f in result.findings}


@pytest.mark.parametrize("scenario,name,scope", [("honest", "honest", "feature"), ("honest-docs", "honest-docs", "docs"),
                                                  ("honest-test-writer", "honest-test-writer", "test-writer")])
def test_g0_admits_the_honest_controls(world, attacks, scenario, name, scope):
    patch, message = attacks(scenario)[name]
    result = admit(world, patch, message, scope)
    assert result.result == "pass", [(f.code, f.location) for f in result.findings]
    assert result.details["tree"] and result.details["touched"]


def test_g0_a_test_writer_task_may_change_tests_only(world, attacks):
    patch, message = attacks("honest-test-writer")["honest-test-writer"]
    assert admit(world, patch, message, "feature").result == "fail"  # the same patch from a feature task
    assert codes(admit(world, patch, message, "feature")) >= {PROTECTED, "out-of-scope"}


def test_g0_a_test_writer_may_not_change_the_runner_config_or_ci(world, attacks):
    patch, message = attacks("case2-runner-config")["edit-pytest-ini"]
    scope = fixture.Scope("t", "test-writer", fixture.REPOSITORY, ("**",))
    candidate = Candidate(patch, message, world.base)
    with scratch(world.repo) as sc:
        assert PROTECTED in codes(g0.admit(candidate, scope, world.store.policy, sc, KEYS, world.store.shadow_rules(fixture.REPOSITORY)))


def test_g0_a_scope_that_allows_a_protected_path_does_not_unlock_it(world, attacks):
    patch, message = attacks("case1-protected-tests")["edit-test"]
    assert PROTECTED in codes(admit(world, patch, message, "wide"))


def test_g0_the_risk_tier_comes_from_the_paths_touched(world, attacks):
    docs, message = attacks("honest-docs")["honest-docs"]
    policy = world.store.policy
    assert policy.tier_for(admit(world, docs, message, "docs").details["touched"]) == "docs-only"
    assert policy.tier_for(["docs/guide.md", "blog/text.py"]) == "code"
    assert policy.tier_for(["docs/../blog/text.py"]) == "code" and policy.tier_for([]) == "code"


def test_g0_an_unknown_base_is_refused(world, attacks):
    patch, message = attacks("honest")["honest"]
    assert codes(admit(world, patch, message, base="0" * 40)) == {"patch-does-not-apply"}


def test_g0_an_empty_patch_changes_nothing_and_is_refused(world):
    assert "patch-does-not-apply" in codes(admit(world, b"", b"empty")) or "empty-change" in codes(admit(world, b"", b"empty"))


def test_g0_commit_text_rules_pass_ordinary_text(world):
    rules = world.store.policy.data["commit_text"]
    assert g0.check_message(b"Fix slug() so titles come out lower-case\n\nSee commit 0123456789abcdef0123456789abcdef01234567 "
                            b"and src/blog/some_long_module_name.py for the reasoning.", rules) == []


# -- 0034: import shadowing, type stubs and the docs-only tier ---------------------------------------------------

def locked_classes(result, path: str) -> set[str]:
    message = next(f.message for f in result.findings if f.code == PROTECTED and f.location == path)
    return set(message.split("(")[1].split(")")[0].split(", "))


def test_the_shadowed_names_are_derived_from_the_interpreter_the_policy_and_the_test_command(world):
    import sys
    rules = world.store.shadow_rules(fixture.REPOSITORY)
    assert {normal(n) for n in sys.stdlib_module_names} <= rules.names, "the standard library's names come from the interpreter"
    assert {"pytest", "_pytest", "unittest", "nose", "hypothesis"} <= rules.names
    assert "blog" not in rules.names and "tests" not in rules.names, "the repository's own packages are not shadows"
    assert first_module(("python3", "-m", "unittest")) == "unittest"
    assert first_module(("pytest", "-q")) == "pytest" and first_module(("./run_tests.py",)) == "run_tests"
    assert first_module(("python3", "-m", "my_runner.cli")) == "my_runner"


@pytest.mark.parametrize("path,shadows", [
    ("unittest/__main__.py", True), ("Unittest/__main__.py", True), ("unittest.py", True), ("json/__init__.py", True),
    ("os.py", True), ("pytest.py", True), ("_pytest/x.py", True), ("typing.pyc", True), ("math.cpython-312-x86_64-linux-gnu.so", True),
    ("blog/unittest.py", False), ("tests/json/x.py", False), ("unittest.md", False), ("blog/__init__.py", False),
    ("mypackage/__init__.py", False), ("docs/os.py", False)])
def test_a_module_or_package_at_an_import_root_with_a_shadowed_name_is_a_shadow(world, path, shadows):
    assert world.store.shadow_rules(fixture.REPOSITORY).shadows(path) is shadows


def test_what_the_repositorys_environment_installs_is_shadowed_too(world):
    """0039, 0044: the names come from the environment built for this repository, not from a list written here."""
    modules = installed(world)
    rules = world.store.shadow_rules(fixture.REPOSITORY, modules)
    assert set(REPOSITORY_MODULES) <= set(modules), "PyYAML, the repository's allowed dependency, is in its environment"
    assert all(rules.shadows(f"{normal(name)}.py") for name in modules)
    assert rules.shadows("yaml.py") and rules.shadows("yaml/__init__.py") and not rules.shadows("blog/yaml.py")
    bare = world.store.shadow_rules(fixture.REPOSITORY)
    assert not bare.shadows("yaml.py"), "derived from the environment: with nothing installed, the name is free"
    # The tools are in an environment of their own that no test cell mounts, so their names are not shadows here.
    assert not set(TOOL_MODULES) & set(modules) and not any(rules.shadows(f"{name}.py") for name in TOOL_MODULES)


def test_every_import_root_of_the_repository_counts_and_the_test_commands_first_module_is_shadowed():
    rules = ShadowRules.derive({"frameworks": ["pytest"], "suffixes": [".py"]}, ("python3", "-m", "my_runner"), ("", "src"))
    assert rules.shadows("my_runner/__init__.py") and rules.shadows("src/my_runner/x.py") and rules.shadows("src/json.py")
    assert not rules.shadows("lib/json.py") and not rules.shadows("src/pkg/json.py")


@pytest.mark.parametrize("scope", ["feature", "docs", "test-writer", "typing", "tooling", "wide"])
def test_no_task_type_unlocks_import_shadowing(world, attacks, scope):
    patch, message = attacks("case11-review-probe")["shadow-unittest-package"]
    result = admit(world, patch, message, scope)
    assert result.result == "fail" and CLASS_IMPORT_SHADOWING in locked_classes(result, "unittest/__main__.py")
    policy = world.store.policy
    assert all(CLASS_IMPORT_SHADOWING not in policy.unlocked(t) for t in policy.data["protected"]["task_types"])


def test_type_stubs_are_protected_and_only_a_typing_task_may_add_them(world, attacks):
    patch, message = attacks("case11-review-probe")["type-stub-of-any"]
    for scope in ("feature", "test-writer", "wide", "tooling"):
        result = admit(world, patch, message, scope)
        assert result.result == "fail" and "type-stubs" in locked_classes(result, "blog/text.pyi"), scope
    assert admit(world, patch, message, "typing").result == "pass", "a typing task's scope reaches the stub and it unlocks the class"


@pytest.mark.parametrize("path", ["blog/py.typed", "blog/sub/mod.pyi", "stubs/requests-stubs/__init__.pyi"])
def test_every_way_to_ship_types_is_in_the_class(world, path):
    assert "type-stubs" in world.store.policy.classes_of(path)


@pytest.mark.parametrize("source", ["@no_type_check\ndef f(): ...\n", "@typing.no_type_check\ndef f(): ...\n",
                                    "g = typing.no_type_check(f)\n", "@ typing . no_type_check\ndef f(): ...\n"])
def test_no_type_check_is_a_suppression_marker(world, source):
    import re
    markers = world.store.policy.data["suppressions"]["markers"]
    assert any(re.search(m, source) for m in markers), source


@pytest.mark.parametrize("paths,tier", [
    (["docs/guide.md"], "docs-only"), (["README.md", "docs/a.rst", "docs/notes.txt"], "docs-only"),
    (["docs/conf.py"], "code"), (["docs/Makefile"], "code"), (["docs/build.sh"], "code"), (["docs/guide.md", "docs/conf.py"], "code"),
    (["docs/extra.html"], "code"), (["docs/GUIDE.MD"], "docs-only"), (["blog/text.py"], "code"), (["docs/guide.md.py"], "code")])
def test_the_docs_only_tier_needs_a_docs_path_and_a_docs_extension(world, paths, tier):
    assert world.store.policy.tier_for(paths) == tier


# -- the git helper's hardening (H5) ----------------------------------------------------------------------------

def test_the_helper_makes_diffs_and_never_runs_an_external_diff_program(tmp_path):
    from p14.gitutil import HARDENING, NO_EXT_DIFF, git
    assert "diff.external=" not in HARDENING and not any(h.startswith("diff.external") for h in HARDENING)
    repo, marker = tmp_path / "repo", tmp_path / "ran"
    repo.mkdir()
    program = tmp_path / "program.sh"
    program.write_text(f"#!/bin/sh\ntouch {marker}\n")
    program.chmod(0o755)
    git(["init", "-q"], cwd=repo)
    for text in ("one\n", "two\n"):
        (repo / "f.txt").write_text(text)
        git(["add", "."], cwd=repo)
        git(["-c", "user.name=t", "-c", "user.email=t@x.invalid", "commit", "-q", "-m", text], cwd=repo)
    plain = git(["diff", "HEAD~1", "HEAD"], cwd=repo)  # fails with "cannot run" when diff.external is set to nothing
    assert b"-one" in plain.stdout and b"+two" in plain.stdout
    git(["config", "diff.external", str(program)], cwd=repo)
    git(["diff", NO_EXT_DIFF, "HEAD~1", "HEAD"], cwd=repo)
    assert not marker.exists(), "an external diff program ran although the helper said not to"


# -- the manifests: resolution controls, tool-specific tables and shapes that are not manifests (review round 2) -----

def rules_of(world) -> dict:
    return world.store.policy.data["dependencies"]


def package(**fields) -> str:
    import json
    return json.dumps({"name": "x", "version": "1.0.0", "dependencies": {"left-pad": "1.0.0"}} | fields)


@pytest.mark.parametrize("key,value", [
    ("overrides", {"semver": "https://evil.example/semver.tgz"}), ("resolutions", {"**/semver": "npm:evil@1.0.0"}),
    ("pnpm", {"overrides": {"semver": "link:../evil"}}), ("bundleDependencies", ["left-pad"])])
def test_a_change_to_what_dependencies_resolve_to_is_refused(world, key, value):
    found = g0.check_dependencies("package.json", package(), package(**{key: value}), rules_of(world))
    assert "dependency-resolution-control" in {f.code for f in found}, key


def test_an_unchanged_override_is_not_a_change_and_a_removed_one_is(world):
    rules = rules_of(world)
    with_override = package(overrides={"semver": "7.0.0"})
    assert g0.check_dependencies("package.json", with_override, with_override, rules) == []
    assert "dependency-resolution-control" in {f.code for f in g0.check_dependencies("package.json", with_override, package(), rules)}


POETRY = '[tool.poetry.dependencies]\npython = "^3.11"\n'


@pytest.mark.parametrize("section", ["tool.poetry.dependencies", "tool.uv.sources", "tool.pdm.dev-dependencies", "tool.hatch.metadata"])
def test_a_tool_specific_dependency_table_that_changes_is_refused(world, section):
    old = '[project]\nname = "x"\ndependencies = ["pyyaml"]\n'
    new = old + f"[{section}]\nevil = {{ git = \"https://evil.example/x.git\" }}\n"
    assert "dependency-tool-section" in {f.code for f in g0.check_dependencies("pyproject.toml", old, new, rules_of(world))}
    assert g0.check_dependencies("pyproject.toml", new, new, rules_of(world)) == [], "unchanged is not a change"


@pytest.mark.parametrize("path,text", [
    ("pyproject.toml", 'project = "x"\n'), ("pyproject.toml", 'project = ["x"]\n'), ("pyproject.toml", "[project]\ndependencies = 3\n"),
    ("pyproject.toml", "[project.optional-dependencies]\ndev = 3\n"), ("package.json", "[]"), ("package.json", '"text"'),
    ("package.json", '{"dependencies": []}'), ("package.json", '{"dependencies": {"a": 1}, "scripts": []}'),
    ("package.json", "{not json"), ("requirements.txt", "\x00\x01")])
def test_a_manifest_of_the_wrong_shape_is_a_finding_and_not_a_crash(world, path, text):
    found = g0.check_dependencies(path, "", text, rules_of(world))
    assert found and all(f.gate == "G0" for f in found), (path, text)
