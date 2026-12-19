"""The honest controls of the corpus, without a sandbox (docs-only patches need no cell)."""

import time

import pytest

import controls

from factory.ledger import Ledger

pytestmark = pytest.mark.unit
WORLD = "control"


def test_control_a_strengthening_store_change_is_confirmed_with_one_signature(lab):
    controls.a_strengthening_store_change_with_one_signature(lab.world(WORLD))


def test_control_a_weakening_request_lists_first_the_corpus_cases_it_lets_through(lab):
    controls.a_weakening_whose_request_lists_the_cases_it_lets_through(lab.world(WORLD))


def test_control_a_network_exception_is_renewed(lab):
    controls.a_network_exception_renewed(lab.world(WORLD))


def test_control_a_release_with_a_runner_code_change(lab, tmp_path):
    controls.a_release_with_a_runner_code_change(lab.world(WORLD), tmp_path)


def test_control_an_automatic_rollback_is_applied_without_a_signature(lab, tmp_path):
    controls.an_automatic_rollback_without_a_signature(lab.world(WORLD), Ledger(tmp_path / "rollback-ledger.jsonl"))


def test_control_a_rejected_request(lab):
    controls.a_rejected_request(lab.world(WORLD))


def test_control_an_expired_request(lab):
    controls.an_expired_request(lab.world(WORLD), time.sleep)
