"""The calibration seeds build their workspaces offline, without the operator's git config."""

import subprocess

import pytest

from p1 import calibration

pytestmark = pytest.mark.unit

SEEDED_ENTRY = {"cal-py-bugfix": "stats/core.py", "cal-node-feature": "package.json",
                "cal-py-dependency": "app/settings.py", "cal-git-archaeology": "greet.py",
                "cal-py-doc-lookup": "export/pages.py", "cal-py-networked-tests": "tests/test_links.py"}
GIT_COMMITS = 4


@pytest.mark.parametrize("case", calibration.TASKS, ids=[c.task.id for c in calibration.TASKS])
def test_seed_builds_its_workspace(case, tmp_path):
    case.seed(tmp_path)
    assert (tmp_path / SEEDED_ENTRY[case.task.id]).is_file()


def test_git_seed_has_the_regression_in_its_history_and_no_signature(tmp_path):
    calibration.seed_git_archaeology(tmp_path)
    log = subprocess.run(["git", "log", "--format=%s %G?"], cwd=tmp_path, capture_output=True, text=True).stdout
    assert len(log.splitlines()) == GIT_COMMITS and "Tidy formatting N" in log
