# 0038 The test command's output is bounded on the host while it is produced

Date: 2026-12-17
Capability: factory-owned test command (Z1), sandbox adapters
Builds on: 0024, 0031, 0032
Code: `adapters/sandbox/bounded.py`, both sandbox adapters' `run`, `shared/factory/orchestrator.py` (`_run_tests`),
`shared/cell/factory-test`, `shared/gate/gate_run.py`

## Status

Adopted for P14. Review finding I2 of 17 Dec 2026 (also found by Copilot on the PR).

## Context

`runtime.run` used `subprocess.run(capture_output=True)`, so a test command's whole stdout and stderr were held in the
control plane's memory before `max_output` cut them. The command runs code the agent wrote: a test that prints without end
makes the operator's control plane grow until the deadline, up to 120 s per run and 20 runs per task (0036). G2 did not have
the problem: `gate_run.py` buffers inside a gate cell whose memory is limited.

## Options considered

| Option | Verdict |
|---|---|
| **The exec client is read as it runs; the last `max_output` bytes of each stream are kept, the rest counted and hashed** | Chosen: bounded memory, the full output still bound by hash in the ledger, one helper for both runtimes, nothing to change in the cell |
| Pipe through `head -c` in the cell | Loses the exit status without a fifo, drops the tail (where a failure usually is) and puts more in the cell image |
| Stop reading at the cap | The command blocks on its pipe until the deadline, which turns a noisy test into a slow one |

## Decision

- `adapters/sandbox/bounded.run_bounded` starts the client with pipes, reads both streams on threads, keeps the last
  `max_output` bytes of each, counts every byte, and hashes each stream incrementally. A deadline kills the client. The
  result is an `ExecResult` with `dropped_bytes`, `output_bytes` and `output_sha256` (the hash of the two stream hashes).
  Both adapters' `run` use it; `run` takes `max_output`, which `_run_tests` passes from the command.
- The `test-run-finished` event carries `output_sha256`, `output_bytes`, `output_truncated` and `output_dropped_bytes`.
  The agent's `factory-test` prints that the output was cut.
- `gate_run.py` (in the gate cell) now reads each step's output the same way, keeping the last 20 KB and marking
  `output_truncated`; a detached process holding the pipe no longer blocks it after the kill.

## What was checked

Unit tests: 25 MiB of output leaves the tail, the count and the hash of the whole; 125 MiB makes the caller's resident
set grow by under 32 MiB; both streams are bounded and the exit code kept; an endless writer ends at the deadline with
`timed_out`. In a real cell, a test that writes 1 GiB to stdout leaves the control plane's resident memory growth under
the stated bound of 128 MiB (the sampled figure is in the test-user-containment record), the event says `output_truncated:
true`, and the run ends. In a gate cell a step that writes 250 MiB is held to 20 KB.

## Consequences

- The caller still reads the whole stream, so a flood costs the control plane CPU for as long as the command writes
  (bounded by the 120 s deadline), not memory.
- The sandbox interface and adapters are part of the gate-set version (0040).

## Re-evaluate when

The runtime can cap a cell's output itself, or the exec call can stream to a file the caller reads the tail of.
