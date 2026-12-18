"""The source list, its approval, and the seeded draws."""

import json
import subprocess

import pytest

from factory import events as ev
from factory.manifest import OperatorKey
from conftest import ROOT
from p10 import catalogue, corpus

pytestmark = pytest.mark.unit

P18_VERIFIER = "prototypes/p18-confirmation-flow/src/p18/verifier.py"
SEED = "a" * 64
OTHER_SEED = "b" * 64
GOOD_ID = "ok-id"
SHORT_ID = "x"
UNKNOWN_CLASS = "nonsense"
PLAIN_HTTP_URL = "http://example.org/x"
URL_WITH_USER = "https://user@example.org/z"
URL_A = "https://example.org/a"
URL_B = "https://example.org/b"
URL_Y = "https://example.org/y"
FORGED = "forged"
ONE_PAGE = "one-page"


def test_the_committed_source_list_is_valid_and_spread():
    sources = catalogue.load()
    per_class = {c: sum(1 for s in sources if s.source_class == c) for c in catalogue.CLASSES}
    for name, wanted in catalogue.TARGETS.items():
        assert per_class[name] >= wanted, f"{name}: {per_class[name]} listed, {wanted} wanted"
    assert len({s.generator for s in sources}) >= 6
    assert sum(1 for s in sources if s.tabs) >= 20
    assert all(s.url.startswith("https://") for s in sources)


def test_validation_names_bad_entries():
    bad = [catalogue.Source(GOOD_ID, PLAIN_HTTP_URL, catalogue.CLASS_API),
           catalogue.Source(GOOD_ID, URL_Y, UNKNOWN_CLASS),
           catalogue.Source(SHORT_ID, URL_WITH_USER, catalogue.CLASS_API)]
    problems = catalogue.validate(bad)
    assert len(problems) >= 4


def write_list(path, url):
    path.write_text(json.dumps({"sources": [{"id": ONE_PAGE, "url": url, "class": catalogue.CLASS_API}]}))


def test_approval_is_bound_to_the_exact_list_and_the_operator_key(tmp_path):
    sources, approval = tmp_path / "sources.json", tmp_path / "approval.json"
    write_list(sources, URL_A)
    key = OperatorKey(tmp_path / "keys").ensure()
    public = key.public.read_text()
    assert catalogue.approval_status(public, sources, approval) == catalogue.NOT_APPROVED
    digest = catalogue.sources_hash(sources)
    approval.write_text(json.dumps({"sources_sha256": digest, "signature": catalogue.sign_hash(digest, key.private)}))
    assert catalogue.approval_status(public, sources, approval) == catalogue.APPROVED
    other = OperatorKey(tmp_path / "other-keys").ensure()
    assert catalogue.approval_status(other.public.read_text(), sources, approval) == catalogue.BAD_SIGNATURE
    write_list(sources, URL_B)
    assert catalogue.approval_status(public, sources, approval) == catalogue.STALE
    approval.write_text(json.dumps({"sources_sha256": catalogue.sources_hash(sources), "signature": FORGED}))
    assert catalogue.approval_status(public, sources, approval) == catalogue.BAD_SIGNATURE


def test_the_fetcher_refuses_without_approval(state_dir, monkeypatch, tmp_path, capsys):
    from p10 import fetch
    monkeypatch.setattr(catalogue, "APPROVAL", tmp_path / "no-approval.json")
    monkeypatch.setattr(corpus, "MANIFEST", tmp_path / "manifest.json")
    monkeypatch.setattr(fetch, "resolve", lambda host: pytest.fail("the network was touched"))
    assert fetch.main([]) == 0  # dry run
    assert fetch.main(["--go"]) == 2
    assert ev.FETCH_NOT_APPROVED in capsys.readouterr().out
    assert not (tmp_path / "manifest.json").exists()


def rows(counts):
    return [{"id": f"{name}-{i:03d}", "class": name} for name, n in counts.items() for i in range(n)]


def test_draws_are_seeded_proportional_and_keep_a_minimum_per_class():
    pool = rows({catalogue.CLASS_REFERENCE: 40, catalogue.CLASS_API: 40, catalogue.CLASS_MAN: 10,
                 catalogue.CLASS_OPEN_WEB: 30})
    first = corpus.draw(pool, 60, 8, SEED, corpus.PURPOSE_QUESTIONS)
    assert first == corpus.draw(list(reversed(pool)), 60, 8, SEED, corpus.PURPOSE_QUESTIONS)
    assert first != corpus.draw(pool, 60, 8, OTHER_SEED, corpus.PURPOSE_QUESTIONS)
    per_class = {c: sum(1 for r in first if r["class"] == c) for c in catalogue.CLASSES}
    assert len(first) == 60 and per_class[catalogue.CLASS_MAN] >= 8
    assert per_class[catalogue.CLASS_REFERENCE] == per_class[catalogue.CLASS_API]
    assert len(corpus.draw(pool, 500, 8, SEED, corpus.PURPOSE_QUESTIONS)) == len(pool)


def test_subsets_nest():
    pool = rows({name: 30 for name in catalogue.CLASSES})
    subsets = corpus.subsets(pool, SEED)
    questions = set(subsets[corpus.PURPOSE_QUESTIONS])
    assert len(questions) == corpus.QUESTION_PAGES
    for purpose, size in ((corpus.PURPOSE_RAW, corpus.RAW_PAGES), (corpus.PURPOSE_REPEATS, corpus.REPEAT_PAGES),
                          (corpus.PURPOSE_PILOT, corpus.PILOT_PAGES)):
        assert len(subsets[purpose]) == size and set(subsets[purpose]) <= questions
    assert len(set(subsets[corpus.PURPOSE_PILOT]) & set(subsets[corpus.PURPOSE_RAW])) == 4


def test_the_approval_moves_to_a_presence_signature_once_p18_is_here():
    """Known gap, kept from being forgotten (record `p10-approval-shows-consistency-not-presence`): the approval is
    signed with a plain key any process can use. When P18's verifier is in the checkout, this fails until the
    approval is a P18 confirmation with a presence signature, or a record accepts the gap."""
    verifier = ROOT / P18_VERIFIER
    if not verifier.exists():
        assert catalogue.APPROVAL_KEY_KIND == catalogue.KEY_PLAIN_OPERATOR
        return
    assert catalogue.APPROVAL_KEY_KIND == catalogue.KEY_PRESENCE, (
        "P18's verifier is present: the source-list approval must become a P18 confirmation request")


def test_ssh_keygen_is_there():
    assert subprocess.run(["ssh-keygen", "-Y", "sign", "-h"], capture_output=True).returncode in (0, 1, 255)
