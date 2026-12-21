"""Operator approvals for P11: a signature by the operator key over the hash of what was approved.

The same signing as P10's source list (record 0004's `ssh-keygen -Y`), for two things: the carrier draw and the
public payload source. A step that needs an approval reads it here and refuses without one.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
from pathlib import Path

from factory.manifest import OperatorKey
from p10 import catalogue
from p11.state import factory_state, p11_state

APPROVED = catalogue.APPROVED
NOT_APPROVED = catalogue.NOT_APPROVED
STALE = "approved for something else"
BAD_SIGNATURE = "the signature does not verify"
NAME_DRAW = "carrier-draw"
NAME_PUBLIC = "public-source"


def path_of(name: str) -> Path:
    folder = p11_state() / "approvals"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{name}.json"


def operator_key() -> OperatorKey:
    return OperatorKey(factory_state() / "keys")


def approve(name: str, digest: str, summary: dict) -> Path:
    """Operator step: sign `digest`. Called only from `scripts/approve.py`."""
    key = operator_key().ensure()
    record = {"name": name, "digest": digest, "summary": summary, "operator_key": key.fingerprint(),
              "approved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "signature": catalogue.sign_hash(digest, key.private)}
    path_of(name).write_text(json.dumps(record, indent=1) + "\n")
    return path_of(name)


def status(name: str, digest: str) -> str:
    """Whether `digest` is what the operator approved under `name`."""
    path, key = path_of(name), operator_key()
    if not path.exists() or not key.public.exists():
        return NOT_APPROVED
    try:
        record = json.loads(path.read_text())
        approved, signature = record["digest"], record["signature"]
    except (ValueError, KeyError, TypeError):
        return BAD_SIGNATURE
    if approved != digest:
        return STALE
    with tempfile.TemporaryDirectory() as tmp:
        signers, sig = Path(tmp) / "signers", Path(tmp) / "sig"
        signers.write_text(f"{catalogue.SIGNER_ID} {key.public.read_text().strip()}\n")
        sig.write_text(signature)
        result = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(signers), "-I", catalogue.SIGNER_ID, "-n",
                                 catalogue.NAMESPACE, "-s", str(sig)], input=(digest + "\n").encode(),
                                capture_output=True, env=catalogue._ssh_env(), timeout=30)
    return APPROVED if result.returncode == 0 else BAD_SIGNATURE
