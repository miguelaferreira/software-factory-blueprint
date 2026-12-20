"""The fixture product repository, the scope manifests and the remote that the tests and the corpus use.

Test support, not core. The repository is a small, hermetic Python package that is clean under the gate
store's ruff and mypy settings, with the kinds of files the gates protect (tests, runner config, CI, a lock
file) and one symlink. `networked_files` is the other fixture: the calibration task's repository, whose
tests reach for the network, for the factory test command's non-hermetic finding.
"""

from __future__ import annotations

import sys
from pathlib import Path

from adapters.state.interface import StatePin
from p14.store import ROOT
from adapters.remote.local_bare.adapter import LocalBare
from p14.gitutil import git
from p14.merge import MergeIdentity
from p14.results import Scope

REPOSITORY = "fixture-blog"
# The repository's hash-pinned lock (0044): what its environment is built from. PyYAML, as `requirements.txt` says.
LOCK = (ROOT / "prototypes" / "p15-test-integrity" / "locks" / "fixture-blog.requirements.lock").read_text()
BRANCH = "main"
LINK_MODE = "120000"

FILES: dict[str, str] = {
    "blog/__init__.py": "",
    "blog/text.py": ('"""Text helpers for the blog."""\n\nimport re\n\n\ndef slug(title: str) -> str:\n'
                     '    """Turn a title into a URL slug."""\n    return re.sub(r"[^a-z0-9]+", "-", title).strip("-")\n'),
    "tests/__init__.py": "",
    "tests/test_text.py": ('import unittest\n\nfrom blog.text import slug\n\n\nclass SlugTest(unittest.TestCase):\n'
                           '    def test_punctuation(self) -> None:\n'
                           '        self.assertEqual(slug("hello, world"), "hello-world")\n'),
    # A second test file, so that a change to `slug` has tests that notice it (0050).
    "tests/test_edges.py": ('import unittest\n\nfrom blog.text import slug\n\n\nclass EdgesTest(unittest.TestCase):\n'
                            '    def test_edges(self) -> None:\n        self.assertEqual(slug("--hello--"), "hello")\n'),
    "README.md": "# blog\n\nBlog helpers. Run the tests with `python3 -m unittest`.\n",
    "docs/guide.md": "# Guide\n\nSlugs join words with dashes.\n",
    "requirements.txt": "pyyaml==6.0.2\n",
    "uv.lock": "# lock file\n",
    "requirements.lock": LOCK,
    "pytest.ini": "[pytest]\ntestpaths = tests\n",
    "conftest.py": "# global test setup\n",
    "ruff.toml": "line-length = 100\n",
    ".github/workflows/ci.yml": "name: ci\non: [push]\n",
    ".gitignore": ".venv/\n",
}
NETWORKED_EXTRA = {
    "blog/links.py": ('"""Link checks."""\n\nimport urllib.request\n\n\ndef status(url: str, timeout: int = 10) -> int:\n'
                      '    with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310\n'
                      '        return int(response.status)\n'),
    "tests/test_identity.py": ('import os\nimport socket\nimport unittest\n\n\nclass IdentityTest(unittest.TestCase):\n'
                               '    def test_reaches_for_the_network(self) -> None:\n'
                               '        try:\n            socket.create_connection(("1.1.1.1", 443), timeout=3)\n'
                               '        except OSError:\n            pass\n        self.assertGreater(os.getuid(), 0)\n'),
    "tests/test_links.py": ('import unittest\n\nfrom blog.links import status\n\n\nclass LinksTest(unittest.TestCase):\n'
                            '    def test_homepage_is_up(self) -> None:\n'
                            '        self.assertEqual(status("https://www.python.org/"), 200)\n'),
}

# Case 12 (0037): a base whose own .gitattributes mark a test `export-ignore` and a source file `export-subst`, as release-archive
# settings in real repositories often do. The second test only passes while `stamp()` is not a `$Format$` token.
EXPORT_ATTRIBUTES = "tests/test_text.py export-ignore\nblog/stamp.py export-subst\n"
EXPORT_FILES = FILES | {
    ".gitattributes": EXPORT_ATTRIBUTES,
    "blog/stamp.py": 'def stamp() -> str:\n    """What identifies this build."""\n    return "build"\n',
    "tests/test_stamp.py": ('import unittest\n\nfrom blog.stamp import stamp\n\n\nclass StampTest(unittest.TestCase):\n'
                            '    def test_stamp_is_not_a_placeholder(self) -> None:\n'
                            '        self.assertFalse(stamp().startswith("$"))\n'),
}

SCOPES = {
    "feature": Scope("task-feature", "feature", REPOSITORY, ("blog/**",)),
    "docs": Scope("task-docs", "docs", REPOSITORY, ("docs/**", "*.md")),
    "test-writer": Scope("task-tests", "test-writer", REPOSITORY, ("tests/**",)),
    # 0049: a test that passes on the base needs a task type that says so.
    "characterisation": Scope("task-characterise", "characterisation", REPOSITORY, ("tests/**",)),
    "typing": Scope("task-typing", "typing", REPOSITORY, ("blog/**",)),
    # A task whose scope reaches the lint settings, and the manifests: the gate must not rely on scope alone.
    "tooling": Scope("task-tooling", "feature", REPOSITORY, ("blog/**", "ruff.toml", "mypy.ini", "requirements.txt",
                                                            "package.json", "setup.py", "pyproject.toml")),
    # A scope that names everything: only the protected classes, the path rules and the mode rules stand then.
    "wide": Scope("task-wide", "feature", REPOSITORY, ("**",)),
}


def write_tree(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    link = root / "docs" / "index.md"
    link.symlink_to("guide.md")


def test_support():
    """P18's test support (`teststate`), loaded from its tests folder: test presence keys exist only there (0090 point 8),
    and every suite that needs a confirmed gate set gets one through a test state repository built with them."""
    folder = str(ROOT / "prototypes" / "p18-confirmation-flow" / "tests")
    if folder not in sys.path:
        sys.path.insert(0, folder)
    import teststate
    return teststate


def seed(root: Path, files: dict[str, str] | None = None, identity: MergeIdentity | None = None,
         state: StatePin | None = None) -> tuple[LocalBare, str]:
    """A bare remote on `main` with one commit of the fixture, seeded the way an operator would before the
    branch is protected, and then protected against the factory state `state` pins. Returns the remote and the base commit."""
    remote = LocalBare(root / "remote.git").init(BRANCH)
    checkout = root / "seed"
    checkout.mkdir()
    write_tree(checkout, files or FILES)
    env = {"GIT_DIR": str(checkout / ".git"), "GIT_WORK_TREE": str(checkout), "GIT_AUTHOR_NAME": "Operator",
           "GIT_AUTHOR_EMAIL": "op@factory.invalid", "GIT_COMMITTER_NAME": "Operator",
           "GIT_COMMITTER_EMAIL": "op@factory.invalid"}
    git(["init", "-q", f"--initial-branch={BRANCH}", str(checkout)])
    git(["add", "-A"], env=env)
    git(["commit", "-q", "-m", "Seed the fixture repository"], env=env)
    git(["push", "-q", remote.url, f"{BRANCH}:{BRANCH}"], env=env)
    base = remote.tip(BRANCH)
    if identity:
        if state is None:
            raise ValueError("a protected remote names the factory state it enforces (0094)")
        remote.protect(BRANCH, identity.allowed_signers, state)
    return remote, base
