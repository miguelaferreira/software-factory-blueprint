"""0037: the files G1 and G2 see are exactly the tree G0 judged, whatever the base's .gitattributes say."""

import os
import subprocess

import pytest

from p14 import fixture
from p14.gitutil import MODE_EXEC, MODE_FILE, MODE_LINK, git, scratch

pytestmark = pytest.mark.unit
ATTRIBUTES = "tests/ export-ignore\nblog/stamp.py export-subst\n"
STAMP = 'COMMIT = "$Format:%H$"\n'
TREE_FILES = fixture.FILES | {".gitattributes": ATTRIBUTES, "blog/stamp.py": STAMP, "run.sh": "#!/bin/sh\n"}


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    """A bare repository whose base tree has a symlink, an executable and attributes that make `git archive` drop and rewrite."""
    root = tmp_path_factory.mktemp("export")
    checkout = root / "checkout"
    checkout.mkdir()
    fixture.write_tree(checkout, TREE_FILES)
    (checkout / "run.sh").chmod(0o755)
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x.invalid", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x.invalid"}
    git(["init", "-q", "--bare", str(root / "repo.git")])
    work_env = env | {"GIT_DIR": str(root / "repo.git"), "GIT_WORK_TREE": str(checkout)}
    git(["add", "-A"], env=work_env)
    sha = git(["write-tree"], env=work_env).stdout.decode().strip()
    commit = git(["commit-tree", sha, "-m", "base"], env=env | {"GIT_DIR": str(root / "repo.git")}).stdout.decode().strip()
    return root / "repo.git", sha, commit


def listing_of(sc, sha):
    return {path.decode(): (mode, blob) for mode, kind, blob, path in sc.listing(sha) if kind == "blob"}


def test_the_export_is_the_tree_whatever_the_attributes_say(tree, tmp_path):
    repo, sha, _commit = tree
    with scratch(repo) as sc:
        sc.export(sha, tmp_path / "out")
        assert sc.verify_export(sha, tmp_path / "out") == []
    assert (tmp_path / "out" / "tests" / "test_text.py").is_file(), "export-ignore dropped nothing"
    assert (tmp_path / "out" / "blog" / "stamp.py").read_text() == STAMP, "export-subst rewrote nothing"
    assert (tmp_path / "out" / "docs" / "index.md").is_symlink() and os.readlink(tmp_path / "out" / "docs" / "index.md") == "guide.md"
    assert os.access(tmp_path / "out" / "run.sh", os.X_OK) and not os.access(tmp_path / "out" / "blog" / "text.py", os.X_OK)


def test_git_archive_of_the_same_tree_is_what_the_check_exists_to_catch(tree, tmp_path):
    """The old exporter, and the commit form that expands $Format$: both differ from the tree and are reported."""
    repo, sha, commit = tree
    for name, target in (("tree", sha), ("commit", commit)):
        out = tmp_path / name
        out.mkdir()
        archive = subprocess.run(["git", "--git-dir", str(repo), "archive", "--format=tar", target], capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", str(out)], input=archive, check=True)
        with scratch(repo) as sc:
            problems = sc.verify_export(sha, out)
        assert any(p.startswith("missing: tests/") for p in problems), (name, problems)
        if name == "commit":
            assert "content differs: blog/stamp.py" in problems, problems


@pytest.mark.parametrize("damage,expected", [
    (lambda out: (out / "blog" / "text.py").write_text("x = 1\n"), "content differs: blog/text.py"),
    (lambda out: (out / "README.md").unlink(), "missing: README.md"),
    (lambda out: (out / "extra.py").write_text("x"), "extra: extra.py"),
    (lambda out: (out / "run.sh").chmod(0o644), "mode differs: run.sh"),
    (lambda out: ((out / "docs" / "index.md").unlink(), (out / "docs" / "index.md").symlink_to("other.md")), "content differs: docs/index.md"),
    (lambda out: ((out / "docs" / "index.md").unlink(), (out / "docs" / "index.md").write_text("guide.md")), "mode differs: docs/index.md"),
])
def test_every_difference_between_the_files_and_the_tree_is_reported(tree, tmp_path, damage, expected):
    repo, sha, _commit = tree
    with scratch(repo) as sc:
        sc.export(sha, tmp_path / "out")
        damage(tmp_path / "out")
        assert expected in sc.verify_export(sha, tmp_path / "out")


def test_a_file_system_that_folds_case_makes_two_paths_one_and_the_check_says_so(tmp_path):
    """On a case-insensitive host the second of `A.py` and `a.py` overwrites the first. The tree is then not what is exported."""
    repo = tmp_path / "repo.git"
    git(["init", "-q", "--bare", str(repo)])
    first = git(["hash-object", "-w", "--stdin"], env={"GIT_DIR": str(repo)}, input=b"x = 1\n").stdout.decode().strip()
    second = git(["hash-object", "-w", "--stdin"], env={"GIT_DIR": str(repo)}, input=b"x = 2\n").stdout.decode().strip()
    entries = f"100644 blob {first}\tA.py\n100644 blob {second}\ta.py\n".encode()
    sha = git(["mktree"], env={"GIT_DIR": str(repo)}, input=entries).stdout.decode().strip()
    probe = tmp_path / "Probe"
    probe.write_text("x")
    folds = (tmp_path / "probe").exists()
    with scratch(repo) as sc:
        sc.export(sha, tmp_path / "out")
        problems = sc.verify_export(sha, tmp_path / "out")
    assert bool(problems) is folds, (folds, problems)
