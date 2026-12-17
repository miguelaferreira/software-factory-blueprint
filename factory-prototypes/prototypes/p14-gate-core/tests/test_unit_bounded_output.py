"""0038: the test command's output is bounded on the host while it is produced, not after."""

import hashlib
import resource
import sys

import pytest

from adapters.sandbox.bounded import Tail, run_bounded

pytestmark = pytest.mark.unit
TAIL = 1000
MEBIBYTE = 1 << 20
PRINT = "import sys; w = sys.{stream}.buffer.write; b = bytes(range(256)) * 256\nfor _ in range({chunks}): w(b)\n"


def child(stream: str, chunks: int, extra: str = "") -> list[str]:
    return [sys.executable, "-c", PRINT.format(stream=stream, chunks=chunks) + extra]


def test_only_the_tail_of_each_stream_is_kept_and_the_rest_is_counted_and_hashed():
    done = run_bounded(child("stdout", 400), timeout_s=60, tail_bytes=TAIL)  # 400 x 64 KiB = 25 MiB
    block = bytes(range(256)) * 256
    full = block * 400
    assert done.exit_code == 0 and not done.timed_out and len(done.stdout) <= TAIL
    assert done.dropped_bytes == len(full) - TAIL
    assert done.output_bytes == len(full)
    assert done.output_sha256 == hashlib.sha256(hashlib.sha256(full).digest() + hashlib.sha256(b"").digest()).hexdigest()


def test_the_memory_of_the_caller_does_not_follow_the_output():
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    done = run_bounded(child("stdout", 2000), timeout_s=120, tail_bytes=TAIL)  # 125 MiB
    grown = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before
    unit = 1 if sys.platform == "darwin" else 1024  # ru_maxrss is bytes on macOS and kibibytes elsewhere
    assert done.output_bytes == 2000 * 65536
    assert grown * unit < 32 * MEBIBYTE, f"the caller grew by {grown * unit / MEBIBYTE:.0f} MiB for 125 MiB of output"


def test_both_streams_are_bounded_and_the_exit_code_is_kept():
    done = run_bounded(child("stderr", 100, "sys.exit(3)\n"), timeout_s=60, tail_bytes=TAIL)
    assert done.exit_code == 3 and done.stdout == "" and len(done.stderr) <= TAIL and done.dropped_bytes == 100 * 65536 - TAIL


def test_a_command_that_prints_without_end_is_stopped_at_the_deadline():
    endless = [sys.executable, "-c", "import sys\nb = b'x' * 65536\nwhile True:\n    sys.stdout.buffer.write(b)\n"]
    done = run_bounded(endless, timeout_s=2, tail_bytes=TAIL)
    assert done.timed_out and done.exit_code == -1 and done.output_bytes > TAIL and len(done.stdout) <= TAIL


def test_the_tail_keeps_the_last_bytes_in_order():
    tail = Tail(10)
    for piece in (b"abcdef", b"ghij", b"klm", b"nopqrstu"):
        tail.add(piece)
    assert tail.text() == "lmnopqrstu" and tail.dropped == 11 and tail.total == 21
    assert tail.held < 10 + 8, "chunks wholly before the tail are released"
