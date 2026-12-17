"""0042: a raw measurement record must be the signed manifest of its session plus the pointer to it."""

import json

import pytest

from factory.verify import MANIFEST_KEY, MANIFEST_SUFFIX, raw_matches_its_manifest, raw_records

pytestmark = pytest.mark.unit
SESSION = "20261217T145722-test_user_containment-podman"
BODY = {"session": SESSION, "metrics": {"flood": 1}}
POINTER = {"path": ".factory/manifests/x.json", "signature": "sig"}


def write(directory, raw: dict, manifest: dict | None = BODY):
    path = directory / "20261217T135824Z-test_user_containment-podman.json"
    path.write_text(json.dumps(raw))
    if manifest is not None:
        (directory / f"{SESSION}{MANIFEST_SUFFIX}").write_text(json.dumps(manifest))
    return path


def test_a_raw_record_equal_to_its_manifest_plus_the_pointer_matches(tmp_path):
    path = write(tmp_path, BODY | {MANIFEST_KEY: POINTER})
    assert [p for p, _ in raw_records(str(tmp_path))] == [path]
    assert raw_matches_its_manifest(path, json.loads(path.read_text()))


def test_a_raw_record_whose_numbers_were_edited_does_not_match(tmp_path):
    path = write(tmp_path, {"session": SESSION, "metrics": {"flood": 2}, MANIFEST_KEY: POINTER})
    assert not raw_matches_its_manifest(path, json.loads(path.read_text()))


def test_a_raw_record_with_no_manifest_does_not_match(tmp_path):
    path = write(tmp_path, BODY | {MANIFEST_KEY: POINTER}, manifest=None)
    assert not raw_matches_its_manifest(path, json.loads(path.read_text()))
