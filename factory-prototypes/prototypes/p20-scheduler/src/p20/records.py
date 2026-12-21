"""Signed measurement records for P20 (ids P20-M1 and up), tagged with their conditions: machine, OS, runtime and
version, git host, notification channel and factory commit. Signed with the operator's manifest key, as every record
since 0004."""

from __future__ import annotations

import time
from pathlib import Path

from factory import manifest
from factory.measure import write_record
from p14.store import ROOT
from p18.records import version

MEASUREMENTS = ROOT / "docs" / "measurements" / "p20-scheduler"
STATE_DIR = ROOT / ".factory"
PROTOTYPE = "p20"
LOCAL_HOST = "local bare repositories with pre-receive hooks (stand-in for the git host)"
NO_CHANNEL = "none (recorded by the run)"


def code_tree() -> str:
    """The git tree of the factory's code as it is in the working folder, measurement records left out: what a run
    actually ran. A record made before its code was committed names the commit before it and `dirty`; this tree is
    the one the code's commit must have for `factory-prototypes` minus `docs/measurements`."""
    import os
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory(prefix="p20-tree-") as tmp:
        env = os.environ | {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
        try:
            subprocess.run(["git", "add", "-A", "--", ".", ":(exclude)docs/measurements"], cwd=ROOT, env=env, check=True, capture_output=True)
            return subprocess.run(["git", "write-tree", f"--prefix={ROOT.name}/"], cwd=ROOT.parent, env=env, check=True, capture_output=True, text=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return ""


def conditions(runtime=None, *, git_host: str = LOCAL_HOST, channel: str = NO_CHANNEL, clock: str = "injected") -> dict:
    found = {"prototype": PROTOTYPE, "factory_setup": manifest.git_state(ROOT) | {"code_tree": code_tree()}, "machine": manifest.machine_class(),
             "git": version(["git", "--version"]), "git_host": git_host, "notification_channel": channel, "clock": clock}
    if runtime is not None:
        info = runtime.info()
        found["sandbox_runtime"] = {**info.details, "name": info.name, "version": info.version, "isolation": info.isolation}
    return found


def write(measurement: str, name: str, metrics: dict, found_conditions: dict) -> Path:
    """Write the record `P20-<measurement>`, its signed manifest and the signature under docs/measurements/p20-scheduler."""
    session = f"{time.strftime('%Y%m%dT%H%M%S')}-{name}"
    record = {"id": f"P20-{measurement}", "session": session, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "conditions": found_conditions, "metrics": metrics}
    key = manifest.OperatorKey(STATE_DIR / "keys").ensure()
    record["operator_key"] = {"fingerprint": key.fingerprint(), "public_key": key.public.read_text().strip()}
    path, signature = manifest.write_signed(record, STATE_DIR / "manifests" / f"{session}.json", key)
    record["manifest"] = {"path": str(path.relative_to(ROOT)), "signature": signature.read_text()}
    MEASUREMENTS.mkdir(parents=True, exist_ok=True)
    written = write_record(MEASUREMENTS, name, record)
    (MEASUREMENTS / f"{path.stem}.manifest.json").write_text(path.read_text())
    (MEASUREMENTS / f"{path.stem}.manifest.json.sig").write_text(signature.read_text())
    return written
