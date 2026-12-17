"""Run a client process and keep only the tail of what it prints (0038).

`subprocess.run(capture_output=True)` holds all of a command's output in the caller's memory. For the factory test
command, whose code the agent wrote, that is a way to grow the control plane without limit until the deadline. This
reads both streams as the process runs, keeps the last `tail_bytes` of each, counts what it dropped and hashes
every byte, so memory stays bounded however much is printed and the ledger can still bind the full output by hash.
"""

from __future__ import annotations

import hashlib
import subprocess
import threading
from collections import deque
from dataclasses import dataclass, field

from adapters.sandbox.interface import ExecResult

CHUNK = 65536
JOIN_S = 5


@dataclass
class Tail:
    limit: int
    chunks: deque = field(default_factory=deque)
    held: int = 0
    total: int = 0
    digest: "hashlib._Hash" = field(default_factory=hashlib.sha256)

    def add(self, data: bytes) -> None:
        self.total += len(data)
        self.digest.update(data)
        self.chunks.append(data)
        self.held += len(data)
        while self.held - len(self.chunks[0]) >= self.limit:  # the oldest chunk lies wholly before the tail
            self.held -= len(self.chunks.popleft())

    def text(self) -> str:
        return b"".join(self.chunks)[-self.limit:].decode(errors="replace")

    @property
    def dropped(self) -> int:
        return self.total - min(self.total, self.limit)


def _drain(stream, tail: Tail) -> None:
    while chunk := stream.read(CHUNK):
        tail.add(chunk)


def run_bounded(argv: list[str], *, timeout_s: float, tail_bytes: int, env: dict[str, str] | None = None) -> ExecResult:
    """Like `subprocess.run` with a timeout, but with the last `tail_bytes` of each stream held in memory and no more."""
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, env=env)
    out, err = Tail(tail_bytes), Tail(tail_bytes)
    readers = [threading.Thread(target=_drain, args=(proc.stdout, out), daemon=True),
               threading.Thread(target=_drain, args=(proc.stderr, err), daemon=True)]
    for reader in readers:
        reader.start()
    timed_out = False
    try:
        proc.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        proc.kill()
        proc.wait()
    for reader in readers:
        reader.join(JOIN_S)
    digest = hashlib.sha256(out.digest.digest() + err.digest.digest()).hexdigest()
    return ExecResult(-1 if timed_out else proc.returncode, out.text(), err.text(), timed_out,
                      dropped_bytes=out.dropped + err.dropped, output_sha256=digest, output_bytes=out.total + err.total)
