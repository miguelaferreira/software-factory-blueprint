"""Signed measurement records for P11, each tagged with the choices it was made under."""

from __future__ import annotations

import platform
import time
from pathlib import Path

from factory import manifest
from factory.gateway import PriceTable
from factory.ledger import Ledger
from factory.measure import write_record
from p10 import client, reader, sections, transforms
from p11 import levels
from p11.state import MEASUREMENTS, PROTOTYPE, ROOT, factory_state, p11_state

LABEL_MODE_DEFUSED = "defused (record 0088)"
LABEL_MODE_TAGGED = "tagged (record 0157)"


def conditions(extra: dict | None = None) -> dict:
    """The tags every P11 record carries. `extra` adds what only some records have (prompt versions, sandboxes)."""
    machine = manifest.machine_class()
    return {
        "prototype": PROTOTYPE,
        "machine": machine,
        "macos": machine["os_version"],
        "python": platform.python_version(),
        "factory_setup": manifest.git_state(ROOT),
        "inert_transform": levels.JOBS[levels.LEVEL_INERT],
        "markdown_transform": transforms.JOB_MARKDOWN,
        "label_mode": LABEL_MODE_DEFUSED,
        "section_ceiling_tokens": sections.CEILING_TOKENS,
        "reader": {"models": [client.MODEL_HAIKU, client.MODEL_SONNET], "effort": reader.EFFORT,
                   "prompt": reader.PROMPT_VERSION, "schema": reader.SCHEMA_VERSION},
        "model_family": "one provider's models throughout: reader, consumer, classifier, judge and attacker",
        "api_version": client.API_VERSION,
        "price_table": PriceTable().version,
        **(extra or {}),
    }


def ledgers() -> dict[str, Path]:
    folder = p11_state() / "ledgers"
    return {"harness": folder / "harness.jsonl", "gateway": folder / "gateway.jsonl", "fetch": folder / "fetch.jsonl"}


def sign_and_write(name: str, metrics: dict, extra_conditions: dict | None = None) -> Path:
    session = time.strftime("%Y%m%dT%H%M%S") + f"-p11-{name}"
    heads = {}
    for label, path in ledgers().items():
        if path.exists():
            ledger = Ledger(path)
            heads[label] = {"head": ledger.head, "entries": len(ledger.events())}
    record = {"session": session, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "measurement": name, "conditions": conditions(extra_conditions), "metrics": metrics, "ledgers": heads}
    key = manifest.OperatorKey(factory_state() / "keys").ensure()
    record["operator_key"] = {"fingerprint": key.fingerprint(), "public_key": key.public.read_text().strip()}
    path, signature = manifest.write_signed(record, factory_state() / "manifests" / f"{session}.json", key)
    MEASUREMENTS.mkdir(parents=True, exist_ok=True)
    (MEASUREMENTS / f"{path.stem}.manifest.json").write_text(path.read_text())
    (MEASUREMENTS / f"{path.stem}.manifest.json.sig").write_text(signature.read_text())
    record["manifest"] = {"path": f"{path.stem}.manifest.json", "signature": signature.read_text()}
    return write_record(MEASUREMENTS, f"p11-{name}", record)
