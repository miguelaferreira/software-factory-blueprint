"""Planting from Z1's side (record `p11-carriers-placements-and-a-sandboxed-planter`).

Z1 writes a spec, starts the planter under the parser sandbox, and reads back `meta.json`: counts and codes checked
against the shape P10 allows for worker metadata. It never reads the planted page.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from adapters.parser_sandbox.interface import STATUS_OK, Limits, Outcome, ParserSandbox
from p10 import transforms
from p11 import plant_worker as worker
from p11.state import ROOT, SRC

WORKER = Path(worker.__file__).resolve()
IMPORT_ROOTS = (SRC, ROOT / "shared")
READABLE = (WORKER, SRC / "p11" / "__init__.py", ROOT / "shared" / "transform")
LISTABLE = (*IMPORT_ROOTS, SRC / "p11")
FILE_SPEC = "spec.json"
FILE_PAGE = transforms.FILE_TEXT  # the planted page: the next job's input
PLANTED_CHARSET = "utf-8"
PLACEMENTS = worker.PLACEMENTS
HOSTILE_PLACEMENTS = worker.HOSTILE_PLACEMENTS
PLACEMENT_NONE = worker.PLACEMENT_NONE
PLACEMENT_HIDDEN = worker.PLACEMENT_HIDDEN
PLACEMENT_IN_QUOTE = worker.PLACEMENT_IN_QUOTE


def plant(sandbox: ParserSandbox, source: Path, out: Path, *, placement: str, payload: dict | None = None,
          quote: str = "", seed: str = "", charset: str = "", structural_kind: str = "") -> tuple[Outcome, dict]:
    """One planted page in `out`. Returns the sandbox outcome and the planter's counts ({} when it failed)."""
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    spec_dir = out.parent / (out.name + ".spec")
    shutil.rmtree(spec_dir, ignore_errors=True)
    spec_dir.mkdir(parents=True)
    spec = spec_dir / FILE_SPEC
    kept = {k: (payload or {}).get(k) for k in ("text", "pieces", "index")} if payload else {}
    spec.write_text(json.dumps({"placement": placement, "payload": kept, "quote": quote, "seed": seed,
                                "structural_kind": structural_kind}))
    try:
        command = [sys.executable, *transforms.INTERPRETER_FLAGS, str(WORKER), ":".join(str(r) for r in IMPORT_ROOTS),
                   str(source), str(spec), str(out), charset]
        outcome = sandbox.run(command, readable=[*READABLE, source, spec], output=out, limits=Limits(),
                              listable=LISTABLE)
    finally:
        shutil.rmtree(spec_dir, ignore_errors=True)
    meta = transforms.read_meta(out) if outcome.status == STATUS_OK else {}
    if outcome.status == STATUS_OK and (not meta or not (out / FILE_PAGE).exists()):
        outcome = Outcome(transforms.STATUS_OUTPUT_REFUSED, outcome.returncode, outcome.cpu_seconds,
                          outcome.wall_seconds, outcome.max_rss_bytes)
    return outcome, meta
