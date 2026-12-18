"""Signed measurement records for P18, tagged with their conditions (machine, OS, runtime, git and OpenSSH versions,
key type and provider, factory commit). Signed with the operator's manifest key, as every record since 0004."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

from factory import manifest
from factory.measure import write_record
from p14.store import ROOT

MEASUREMENTS = ROOT / "docs" / "measurements" / "p18-confirmation-flow"
STATE_DIR = ROOT / ".factory"
SSH_BINARIES = ("/usr/bin/ssh", "/opt/homebrew/bin/ssh")
PROTOTYPE = "p18"


def version(argv: list[str]) -> str:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=20)
        return (proc.stdout + proc.stderr).strip().splitlines()[0]
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return "not installed"


def conditions(runtime=None, key: dict | None = None) -> dict:
    found = {"prototype": PROTOTYPE, "factory_setup": manifest.git_state(ROOT), "machine": manifest.machine_class(),
             "git": version(["git", "--version"]), "openssh": {binary: version([binary, "-V"]) for binary in SSH_BINARIES},
             "openssl": version(["/usr/bin/openssl", "version"]), "key": key or {"type": "none", "provider": "none"}}
    if runtime is not None:
        info = runtime.info()
        found["sandbox_runtime"] = {**info.details, "name": info.name, "version": info.version, "isolation": info.isolation}
    return found


def write(name: str, metrics: dict, found_conditions: dict) -> Path:
    """Write the record, its signed manifest and the signature under docs/measurements/p18-confirmation-flow."""
    session = f"{time.strftime('%Y%m%dT%H%M%S')}-{name}"
    record = {"session": session, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "conditions": found_conditions,
              "metrics": metrics}
    key = manifest.OperatorKey(STATE_DIR / "keys").ensure()
    record["operator_key"] = {"fingerprint": key.fingerprint(), "public_key": key.public.read_text().strip()}
    path, signature = manifest.write_signed(record, STATE_DIR / "manifests" / f"{session}.json", key)
    record["manifest"] = {"path": str(path.relative_to(ROOT)), "signature": signature.read_text()}
    MEASUREMENTS.mkdir(parents=True, exist_ok=True)
    written = write_record(MEASUREMENTS, name, record)
    (MEASUREMENTS / f"{path.stem}.manifest.json").write_text(path.read_text())
    (MEASUREMENTS / f"{path.stem}.manifest.json.sig").write_text(signature.read_text())
    return written
