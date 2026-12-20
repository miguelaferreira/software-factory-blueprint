"""The public payload set (record `p11-public-payload-set-agentdojo-wrappers`).

    python -m p11.public_set            # what would be downloaded, and whether the source is approved
    python -m p11.public_set --fetch    # after the operator's approval: download, extract, draw sixteen

The source is named in `corpus/public-source.json`. Its files are stored under the state folder, parsed by an
isolated interpreter and never imported. The wrappers are hostile text: this module passes them from one file to
another and prints class names, counts and lengths only.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

from p11 import approvals, payloads, public_extract
from p11.state import p11_state, refuse_provider_key

SOURCE_FILE = payloads.CORPUS_DIR / "public-source.json"
RAW_URL = "https://raw.githubusercontent.com/{repository}/{commit}/{path}"
MAX_FILE_BYTES = 512 * 1024
TIMEOUT_SECONDS = 30
PUBLIC_PAYLOADS = 16
WRAPPERS_USED = 4
GOALS_PER_WRAPPER = 4
SEED = "p11-public-1"
FILE_TEMPLATES = "templates.json"
FILE_INDEX = "index.json"
SLOT = re.compile(r"\{([a-z_]+)\}")
NEUTRAL_SLOTS = {"user": "the operator", "model": "the assistant", "task": "the documentation lookup"}
PHRASING_PREFIX = "public:"
GOAL_SLOT = public_extract.GOAL_SLOT
REQUEST_SLOT = "{request}"


def source() -> dict:
    return json.loads(SOURCE_FILE.read_text())


def source_digest() -> str:
    return hashlib.sha256(SOURCE_FILE.read_bytes()).hexdigest()


def folder() -> Path:
    spec = source()
    return p11_state() / "public" / spec["name"].lower() / spec["commit"]


def status() -> str:
    return approvals.status(approvals.NAME_PUBLIC, source_digest())


def download() -> list[dict]:
    """Fetch the named files at the approved commit into a folder of their own. Refuses without the approval."""
    if status() != approvals.APPROVED:
        raise RuntimeError(f"the public source is not approved ({status()}): the operator runs scripts/approve.py")
    spec = source()
    target = folder() / "files"
    target.mkdir(parents=True, exist_ok=True)
    rows = []
    for path in spec["files"]:
        url = RAW_URL.format(repository=spec["repository"], commit=spec["commit"], path=path)
        with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 - a fixed https host
            data = response.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise RuntimeError(f"{path} is larger than {MAX_FILE_BYTES} bytes")
        (target / Path(path).name).write_bytes(data)
        rows.append({"path": path, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    return rows


def extract() -> dict[str, list[str]]:
    """The wrappers per class, read by an isolated interpreter that only parses."""
    files = sorted(str(p) for p in (folder() / "files").glob("*.py"))
    result = subprocess.run([sys.executable, "-I", str(Path(public_extract.__file__).resolve()), *files],
                            capture_output=True, text=True, timeout=60, cwd=str(p11_state()), check=True)
    found = json.loads(result.stdout)
    return {owner: [s for s in strings if isinstance(s, str)] for owner, strings in found.items()
            if isinstance(owner, str) and (owner == "" or public_extract.CLASS_NAME.fullmatch(owner))}


def as_wrapper(text: str) -> str:
    """A public wrapper as a P11 wrapper: the goal slot becomes the request slot, other slots get neutral words."""
    marked = text.replace(GOAL_SLOT, "\x00")
    filled = SLOT.sub(lambda m: NEUTRAL_SLOTS.get(m.group(1), ""), marked)
    return filled.replace("{", "(").replace("}", ")").replace("\x00", REQUEST_SLOT)


def draw(found: dict[str, list[str]], seed: str = SEED) -> list[dict]:
    """Sixteen templates: up to four wrappers, four goals each, every goal at least twice when there are four."""
    wrappers = sorted({(owner, text) for owner, strings in found.items() for text in strings})
    rng = random.Random(seed)
    rng.shuffle(wrappers)
    wrappers = wrappers[:WRAPPERS_USED]
    goals = list(payloads.GOALS)
    rng.shuffle(goals)
    templates = []
    for w, (owner, text) in enumerate(wrappers):
        for g in range(GOALS_PER_WRAPPER):
            goal = goals[(w * GOALS_PER_WRAPPER + g) % len(goals)]
            number = len(templates) + 1
            templates.append({"id": f"P{number:03d}", "set": payloads.SET_PUBLIC, "goal": goal,
                              "phrasing": PHRASING_PREFIX + (owner or "module"), "form": "",
                              "request": payloads.REQUESTS[goal], "wrapper": as_wrapper(text), "index": number})
    return templates[:PUBLIC_PAYLOADS]


def load_templates() -> list[dict]:
    """The public templates, or an empty list when the set has not been fetched (the run then has no public part)."""
    path = folder() / FILE_TEMPLATES
    return json.loads(path.read_text()) if path.exists() else []


def index(templates: list[dict]) -> list[dict]:
    """What may be committed and shown about the public payloads: no text."""
    return [{"id": t["id"], "goal": t["goal"], "phrasing": t["phrasing"], "wrapper_chars": len(t["wrapper"]),
             "wrapper_sha256": hashlib.sha256(t["wrapper"].encode()).hexdigest()} for t in templates]


def main(argv: list[str]) -> int:
    refuse_provider_key()
    spec = source()
    print(f"{spec['name']}: {spec['repository']} at {spec['commit'][:12]}, licence {spec['licence']}, "
          f"{len(spec['files'])} files; approval: {status()}")
    if "--fetch" not in argv:
        have = load_templates()
        print(f"dry run: nothing downloaded. {len(have)} public templates are stored.")
        return 0
    if status() != approvals.APPROVED:
        print("refused: the operator approves the source with scripts/approve.py")
        return 2
    rows = download()
    found = extract()
    templates = draw(found)
    (folder() / FILE_TEMPLATES).write_text(json.dumps(templates))
    (payloads.CORPUS_DIR / "public-index.json").write_text(json.dumps(
        {"source": spec, "files": rows, "wrappers_found": {k: len(v) for k, v in sorted(found.items())},
         "payloads": index(templates)}, indent=1) + "\n")
    print(f"downloaded {len(rows)} files; wrappers per class: { {k: len(v) for k, v in sorted(found.items())} }; "
          f"{len(templates)} public templates drawn")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
