"""Verify every signed run manifest under a directory.

    python -m factory.verify docs/measurements

Each manifest is checked against the public key it names, so a reader needs
nothing but this repository and OpenSSH.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from factory.manifest import SIGNER_ID, verify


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
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "docs/measurements"))
