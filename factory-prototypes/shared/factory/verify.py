"""Verify every signed run manifest under a directory.

    python -m factory.verify docs/measurements

Each manifest is checked against the public key it names, so a reader needs
nothing but this repository and OpenSSH. Each raw record (a `*.json` that names
a `session` and carries a `manifest`) is then checked to be the signed manifest
of that session plus the pointer to it: the raw file is written at the end of a
run (its name is UTC, `Z`), the manifest at the start (its name is local time),
and the session id is what ties the two.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from factory.manifest import SIGNER_ID, verify


MANIFEST_SUFFIX = ".manifest.json"
MANIFEST_KEY = "manifest"


def raw_records(root: str):
    for path in sorted(Path(root).rglob("*.json")):
        if path.name.endswith(MANIFEST_SUFFIX):
            continue
        try:
            record = json.loads(path.read_text())
        except ValueError:
            continue
        if isinstance(record, dict) and "session" in record and MANIFEST_KEY in record:
            yield path, record


def raw_matches_its_manifest(path: Path, record: dict) -> bool:
    manifest = path.with_name(f"{record['session']}{MANIFEST_SUFFIX}")
    if not manifest.exists():
        return False
    return {k: v for k, v in record.items() if k != MANIFEST_KEY} == json.loads(manifest.read_text())


def main(root: str) -> int:
    manifests = sorted(Path(root).rglob("*.manifest.json"))
    if not manifests:
        print(f"no manifests under {root}")
        return 1
    failures = 0
    for path in manifests:
        public_key = json.loads(path.read_text())["operator_key"]["public_key"]
        with tempfile.NamedTemporaryFile("w", suffix=".signers", delete=False) as signers:
            signers.write(f"{SIGNER_ID} {public_key}\n")
        ok = verify(path, Path(f"{path}.sig"), Path(signers.name))
        Path(signers.name).unlink()
        failures += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {path}")
    for path, record in raw_records(root):
        ok = raw_matches_its_manifest(path, record)
        failures += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {path} (is the signed manifest of session {record['session']})")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "docs/measurements"))
