"""Signed measurement records for P12, tagged with the conditions they hold for."""

from __future__ import annotations

import os
import platform
import time
from pathlib import Path

from factory import manifest
from factory.measure import write_record
from p12 import snapshot
from p12.rules import Rules
from p12.service import ROOT, STATE

PROTOTYPE = "p12-package-path"
MEASUREMENTS = ROOT / "docs" / "measurements" / PROTOTYPE
RECORD_ENV = "FACTORY_RECORD"
FACTORY_STATE = STATE.parent


class DirtyTree(RuntimeError):
    """A record names a commit; it can't be made from files that aren't in one."""


def recording() -> bool:
    return os.environ.get(RECORD_ENV) == "1"


def record(name: str, metrics: dict, runtime=None, inputs: dict | None = None, conditions: dict | None = None) -> Path:
    machine, setup = manifest.machine_class(), manifest.git_state(ROOT)
    if setup["dirty"]:
        raise DirtyTree("commit first, then record")
    session = time.strftime("%Y%m%dT%H%M%S") + f"-p12-{name}"
    found = {
        "session": session, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "measurement": name, "metrics": metrics,
        "conditions": {
            "prototype": PROTOTYPE, "machine": machine, "python": platform.python_version(), "factory_setup": setup,
            "runtime": f"{runtime.name} {runtime.info().version}" if runtime else "none: host only", "snapshot": snapshot.DATE,
            "name_lists": snapshot.name_lists(), "rules": Rules.load().__dict__, **(conditions or {})},
        "inputs": inputs or {}}
    key = manifest.OperatorKey(FACTORY_STATE / "keys").ensure()
    found["operator_key"] = {"fingerprint": key.fingerprint(), "public_key": key.public.read_text().strip()}
    path, signature = manifest.write_signed(found, FACTORY_STATE / "manifests" / f"{session}.json", key)
    MEASUREMENTS.mkdir(parents=True, exist_ok=True)
    (MEASUREMENTS / f"{path.stem}.manifest.json").write_text(path.read_text())
    (MEASUREMENTS / f"{path.stem}.manifest.json.sig").write_text(signature.read_text())
    return write_record(MEASUREMENTS, f"p12-{name}", found | {"manifest": f"{path.stem}.manifest.json"})
