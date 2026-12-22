"""What the operator's card says about a package's repository: the link the package states, and only that."""

import json

import pytest

from adapters.registry.npm.adapter import NpmRegistry
from adapters.registry.pypi.adapter import PypiRegistry
from conftest import NOW
from p12 import fixtures
from p12.approvals import NOT_LOOKED_UP, card
from p12.testregistry import NPM, PYPI, Registry
from p12.upstream import Overlay

NAME, VERSION = "sample-package", "1.0.0"
REPOSITORY = "https://github.com/sample/sample-package"
TRACKER = f"{REPOSITORY}/issues"
ELSEWHERE = "https://docs.example.com/sample"
FORMS = {NPM: NpmRegistry(), PYPI: PypiRegistry()}


def npm_link(stated) -> str:
    return FORMS[NPM].facts(NAME, json.dumps({"name": NAME, "versions": {}, "time": {}, "repository": stated}).encode()).repository


def pypi_link(links) -> str:
    return FORMS[PYPI].facts(NAME, json.dumps({"info": {"name": NAME, "version": VERSION, "project_urls": links}, "releases": {}}).encode()).repository


@pytest.mark.parametrize("address", [
    REPOSITORY, f"git+{REPOSITORY}.git", "git://github.com/sample/sample-package.git", "git+ssh://git@github.com/sample/sample-package.git"])
def test_every_way_npm_packages_write_a_repository_gives_the_same_link(address):
    assert npm_link({"type": "git", "url": address}) == REPOSITORY
    assert npm_link(address) == REPOSITORY


@pytest.mark.parametrize("address", ["file:///etc/passwd", "javascript:alert(1)", "", None, 7])
def test_what_is_no_repository_address_gives_no_link(address):
    assert npm_link({"url": address}) == ""


def test_the_repository_is_preferred_to_the_issue_tracker():
    assert pypi_link({"Bug Tracker": TRACKER, "Documentation": ELSEWHERE, "Repository": REPOSITORY}) == REPOSITORY


def test_an_issue_tracker_alone_gives_its_repository():
    assert pypi_link({"Bug Tracker": TRACKER}) == REPOSITORY


@pytest.mark.parametrize("links", [{"Homepage": ELSEWHERE}, {}, None])
def test_a_package_without_a_repository_link_gives_none(links):
    assert pypi_link(links) == ""


@pytest.mark.parametrize("ecosystem", [NPM, PYPI])
def test_a_made_up_package_shows_its_repository_as_an_honest_one_does(ecosystem):
    package = fixtures.package(ecosystem, NAME, fixtures.SIZE, NOW, {VERSION: 90}, repository=REPOSITORY)
    form = FORMS[ecosystem]
    facts = form.facts(NAME, Overlay(Registry([package]), None).get(form.metadata_url(NAME)))
    shown = card(facts, VERSION, "", NOW, "an agent", "task-1")
    assert shown.repository_link == REPOSITORY
    assert shown.dependents == NOT_LOOKED_UP
