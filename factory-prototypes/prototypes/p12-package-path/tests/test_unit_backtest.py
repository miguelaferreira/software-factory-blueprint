"""The backtest reads publish times and can't ask for an archive of a reported package."""

import inspect
import json
import re

import pytest

from adapters.registry.npm.adapter import NpmRegistry
from p12 import backtest
from p12.backtest import METADATA_ADDRESS, NOT_A_NAME, NOT_THERE, READ, ArchiveRefused, PublishTimes, collect, rows
from p12.upstream import NotThere

pytestmark = pytest.mark.unit

PLAIN, SCOPED, DOTTED, ARCHIVE_LIKE = "left-thing", "@scope/thing", "client.rko.tariffs.web", "thing.tgz"
NAMES = (PLAIN, SCOPED, DOTTED, ARCHIVE_LIKE)
VERSION, PUBLISHED = "1.0.0", "2026-03-01T00:00:00.000Z"
ARCHIVES = ("https://registry.npmjs.org/left-thing/-/left-thing-1.0.0.tgz", "https://registry.npmjs.org/@scope/thing/-/thing-1.0.0.tgz",
            "https://registry.npmjs.org/left-thing/1.0.0", "https://files.pythonhosted.org/packages/aa/bb/x.whl",
            "https://registry.npmjs.org/left-thing?x=/-/a.tgz", "https://registry.npmjs.org.example/left-thing")
HOSTILE_NAMES = ("left-thing/-/left-thing-1.0.0.tgz", "../left-thing/-/x.tgz", "@scope/thing/-/thing-1.0.0.tgz", "a?b", "a#b", "")


def document(name):
    dist = {"tarball": f"https://registry.npmjs.org/{name}/-/x-{VERSION}.tgz"}  # present in every answer, never followed
    return json.dumps({"name": name, "versions": {VERSION: {"name": name, "version": VERSION, "dist": dist}}, "time": {VERSION: PUBLISHED}}).encode()


class Recorder:
    def __init__(self):
        self.asked = []

    def __call__(self, url):
        self.asked.append(url)
        name = url.rsplit("/", 1)[1].replace("%2f", "/").replace("%2F", "/")
        return document(name)


def test_every_request_is_for_a_metadata_document():
    get = Recorder()
    found = [PublishTimes(get).of(n) for n in NAMES]
    assert [r["outcome"] for r in found] == [READ] * len(NAMES)
    assert all(r["times"][VERSION] == PUBLISHED for r in found)
    assert len(get.asked) == len(NAMES) and all(METADATA_ADDRESS.fullmatch(u) for u in get.asked)


@pytest.mark.parametrize("address", ARCHIVES)
def test_an_archive_address_is_refused_before_it_is_requested(monkeypatch, address):
    get = Recorder()
    monkeypatch.setattr(NpmRegistry, "metadata_url", lambda self, name: address)
    with pytest.raises(ArchiveRefused):
        PublishTimes(get).of(PLAIN)
    assert get.asked == []


@pytest.mark.parametrize("name", HOSTILE_NAMES)
def test_a_name_that_spells_an_archive_path_asks_for_nothing(name):
    get = Recorder()
    assert PublishTimes(get).of(name)["outcome"] == NOT_A_NAME
    assert get.asked == []


def test_there_is_no_way_to_name_a_version_a_file_or_an_address():
    assert list(inspect.signature(PublishTimes.of).parameters) == ["self", "name"]
    source = inspect.getsource(backtest)
    assert len(re.findall(r"self\._get\(", source)) == 1
    assert not re.search(r"tarball|archive_url|artifact|\.archive\(", source)


def test_a_stopped_collection_carries_on_where_it_was(tmp_path):
    def gone(url):
        raise NotThere(url)
    path = tmp_path / "times.jsonl"
    assert collect([PLAIN], PublishTimes(Recorder()), path, 60)["read_now"] == 1
    assert collect([PLAIN, SCOPED], PublishTimes(gone), path, 60) == {"names": 2, "read_before": 1, "read_now": 1, "left": 0}
    assert {n: r["outcome"] for n, r in rows(path).items()} == {PLAIN: READ, SCOPED: NOT_THERE}
