#!/usr/bin/env python3
"""In-cell guard helper (runs as root inside the sandbox; stdlib only).

  hash <dir>             print the harness tree hash (same algorithm as the host)
  emit <kind> <json>     send one event to the broker
  ship                   follow the kernel log and forward every egress-guard
                         rejection to the broker as an egress-blocked event
"""

import hashlib
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

LOG_PREFIX = "FACTORY-BLOCK "
TOKEN_HEADER = "X-Factory-Cell-Token"
EVENTS_PATH = "/v1/cell-events"


def hash_tree(root: str) -> str:
    digest = hashlib.sha256()
    base = Path(root)
    for path in sorted(p for p in base.rglob("*") if p.is_file()):
        digest.update(path.relative_to(base).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def emit(kind: str, data: dict) -> None:
    url = f"http://{os.environ['FACTORY_GW_IP']}:{os.environ['FACTORY_BROKER_PORT']}{EVENTS_PATH}"
    body = json.dumps(dict(data, kind=kind, cell_time=time.time())).encode()
    request = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", TOKEN_HEADER: os.environ.get("FACTORY_CELL_TOKEN", "")})
    for attempt in range(5):
        try:
            urllib.request.urlopen(request, timeout=5).read()
            return
        except OSError:
            time.sleep(0.2 * (attempt + 1))


def parse_block(line: str) -> dict | None:
    if LOG_PREFIX not in line:
        return None
    fields = {}
    for token in line.split(LOG_PREFIX, 1)[1].split():
        if "=" in token:
            key, value = token.split("=", 1)
            fields[key] = value
    return {
        "dst": fields.get("DST", ""),
        "dport": int(fields["DPT"]) if fields.get("DPT", "").isdigit() else None,
        "proto": fields.get("PROTO", ""),
        "src": fields.get("SRC", ""),
        "uid": fields.get("UID", ""),
    }


def ship() -> None:
    try:
        fd = os.open("/dev/kmsg", os.O_RDONLY)
        os.lseek(fd, 0, os.SEEK_END)
    except OSError as exc:
        emit("egress-blocked", {"dst": "", "error": f"kmsg unavailable: {exc}"})
        return
    while True:
        try:
            record = os.read(fd, 8192).decode(errors="replace")
        except OSError:  # EPIPE when the ring buffer overwrote unread records
            continue
        message = record.split(";", 1)[-1]
        block = parse_block(message)
        if block:
            emit("egress-blocked", block)


def main(argv: list[str]) -> int:
    if argv[1] == "hash":
        print(hash_tree(argv[2]))
    elif argv[1] == "emit":
        emit(argv[2], json.loads(argv[3]) if len(argv) > 3 else {})
    elif argv[1] == "ship":
        ship()
    else:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
