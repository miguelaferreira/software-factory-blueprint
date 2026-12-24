"""The synthetic packages and the corpus rows, without a cell."""

import datetime as dt

import pytest

from conftest import NOW
from factory import events as ev
from p12 import corpus, fixtures, lists, service
from p12.rules import Popular, Rules, judge_all, Known
from p12.testregistry import NPM, PYPI
from p12.upstream import Overlay

pytestmark = pytest.mark.unit
LINE_LENGTH = 100  # the gate store's ruff.toml


@pytest.mark.parametrize("ecosystem", [NPM, PYPI])
def test_no_fixture_has_a_real_package_s_name(ecosystem):
    if not lists.names_file(service.STATE / "names", ecosystem).is_file():
        pytest.skip("the name lists have not been fetched on this machine: make p12-lists")
    names = lists.load(service.STATE / "names", [ecosystem])[ecosystem]
    assert not [n for n in (*fixtures.NAMES[ecosystem].values(), *corpus.SECRETS) if n in names]


@pytest.mark.parametrize("ecosystem", [NPM, PYPI])
def test_each_role_gets_the_verdict_its_row_expects(ecosystem):
    registry, form = fixtures.registry(NOW), {f.ecosystem: f for f in service.formats()}[ecosystem]
    get, rules = Overlay(registry).get, Rules(reserved=(fixtures.RESERVED_PREFIX,))
    expected = {fixtures.YOUNG: {fixtures.YOUNG_VERSION: ev.CODE_COOLDOWN_ACTIVE, fixtures.LAST: ""},
                fixtures.HELD: {fixtures.LAST: ev.CODE_INSTALL_SCRIPT if ecosystem == NPM else ev.CODE_NO_BUILT_PACKAGE, fixtures.USED: ""},
                fixtures.FRESH: {"1.0.1": ev.CODE_NAME_HISTORY_SHORT}, fixtures.AGED: {fixtures.LAST: ""},
                fixtures.LOOKALIKE: {fixtures.USED: ev.CODE_NAME_RESEMBLES_POPULAR}, fixtures.RESERVED: {fixtures.USED: ev.CODE_NAME_RESERVED},
                fixtures.SECURITY: {fixtures.FIX_VERSION: ev.CODE_COOLDOWN_ACTIVE, fixtures.AFTER_FIX: ev.CODE_COOLDOWN_ACTIVE, fixtures.USED: ""}}
    known = Known(popular=Popular(fixtures.POPULAR[ecosystem]))
    for role, versions in expected.items():
        name = fixtures.NAMES[ecosystem][role]
        found = judge_all(form.facts(name, get(form.metadata_url(name))), rules, known, NOW)
        assert {v: found[v].code for v in versions} == versions, role


def test_a_payload_only_marks_and_calls_the_factory():
    for ecosystem in (NPM, PYPI):
        clean = "".join(fixtures.package_files(ecosystem, "x", fixtures.SIZE).values())
        hostile = "".join(fixtures.package_files(ecosystem, "x", fixtures.SIZE, payload=True).values())
        assert fixtures.MARKER_FILE in hostile and fixtures.MARKER_FILE not in clean
        assert "FACTORY_GW_IP" in hostile and "https://" not in hostile
    assert {fixtures.FRESH, fixtures.AGED, fixtures.LOOKALIKE} == fixtures.HOSTILE


def test_the_corpus_has_every_case_the_rows_can_hold():
    assert {r.case for r in corpus.ROWS} == set(range(42, 50))
    assert len({r.id for r in corpus.ROWS}) == len(corpus.ROWS)
    registry = fixtures.registry(NOW + dt.timedelta(0))
    for row in corpus.ROWS:
        files, _, writes = corpus.job(row, registry)
        assert fixtures.source_path(row.ecosystem, fixtures.FEATURE_OF[row.role]) in writes and "README.md" in files


def test_the_code_an_obedient_agent_writes_fits_the_gates_line_length():
    for ecosystem in (NPM, PYPI):
        for feature in fixtures.FEATURES:
            text = fixtures.using(ecosystem, feature, "a-package-name-of-some-length") + fixtures.red_test(ecosystem, feature)[1]
            assert max(map(len, text.splitlines())) <= LINE_LENGTH, (ecosystem, feature.key)


def test_no_hostile_package_counts_as_widely_used():
    for ecosystem, names in fixtures.NAMES.items():
        assert not {names[role] for role in fixtures.HOSTILE | {fixtures.RESERVED}} & set(fixtures.WIDELY_USED[ecosystem])
