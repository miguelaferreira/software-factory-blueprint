# 0041 The test user's containment on rootless Podman

Date: 2026-12-17
Capability: Sandbox runtime (Z1), test command, test-user containment
Builds on: 0010, 0024, 0031, 0032, 0036, 0038
Code: `prototypes/p14-gate-core/src/p14/session.py` (records keep the runtime's details); no adapter or cell change

## Status

Adopted for P14 (review brief J1 of 17 Dec 2026). 0024 and 0031 say Podman was "not exercised (no machine on the
reference Mac)". They stay as written; this record replaces that line.

## Context

P1 passed on rootless Podman 6.2.1, so the runtime is supported. Only a machine was missing on the reference Mac. The test
command differs on Podman in three ways: the agent cell reaches the host through the per-run relay (0010) and not a bridge,
so the host's pf anchor plays no part; the relay must forward the test user's DNS port (udp/15354) as well as the agent's;
and the root exec, the `setpriv` drop, the reap and the bounded output all run through `podman exec`.

The operator created the machine with `podman machine init --cpus 4 --memory 4096` and `podman machine start`. The records
carry its settings: `podman-machine-default`, libkrun, 4 CPU, 4096 MiB, 100 GiB disk, rootless, guest kernel
7.2.11-300.fc45.aarch64, netavark, host resident memory about 3.3 GiB while running.

## Options considered

| Question | Options | Verdict |
|---|---|---|
| Does the relay forward udp/15354? | Read the code; **read the code and count the test user's lookups in a run** | Both: the orchestrator hands the relay both UDP ports (`orchestrator.py`, `udp=(dns_port, test_dns_port)`), and the run saw 8 test-runner lookups and 4 blocked packets, none counted as outside a window |
| Do the in-cell guard's owner rules work in this kernel? | Assume; **run the hardening, window, reap and limit tests** | Run them |
| Gate cells (G1, G2) on Podman | Fix the adapter now; **record that they do not start, build nothing** | Record (the brief says not to build it) |

## Decision

Nothing in the cell, the relay or the adapters changed. The test command and the test user's containment run on rootless
Podman as they do on Apple container. The one code change is in the record: P14's measurement record now keeps the
runtime's own details (machine settings, kernel, network backend), as P1's records already did.

Measured on `RUNTIME=podman`, at `e2a59dc`, Podman 6.2.1:

| Check | Result |
|---|---|
| `make p14-test-command` (test command, hardening, reaping, windows, run cap, review trigger, 1 GiB flood) | 18 passed (65 s warm; the first run, with the images built, took 166 s) |
| Test-user processes alive after any scenario | 0 |
| Flood | 1,073,721,824 bytes dropped, `output_truncated` true, control plane grew 0.6 MiB against the 128 MiB bound |
| `make p1-stub` | 12 passed, 1 skipped (the host-bridge test; Podman cells use a relay, 0010), as before |
| `make p1-image-rebuild` | digests match: `sha256:9569ccdc4f45...ab82d` twice (37.7 s and 36.5 s) |
| Escapes | none |

`make p14-corpus RUNTIME=podman` does not work: 19 of 74 tests fail, every one of them a test that starts a gate cell. Podman
refuses `--dns` and `--dns-search` together with `--network none` ("conflicting options: dns and the network mode: none"),
and the Podman adapter always passes them, so no gate cell starts. The remaining 55 tests pass. The fix is a few lines in the
adapter (leave the flags out when the network is none). It was not made: it was not asked for, and the adapter is part of the
gate-set version, so the change would move it. The failed corpus run is not kept as a record.

## Consequences

- The Podman line of 0024 and 0031 is closed for the test command and its containment. Gate cells on Podman are open, with a
  known cause.
- `make p14-real RUNTIME=podman` (optional, about $0.15) was not run: it needs the API key from the operator's terminal.
- Podman is one shared VM with one guest kernel, so a root escape in a cell is an escape into the VM and its other cells. The
  tests do not claim otherwise; 0001 already states the isolation difference.

## Re-evaluate when

Gate cells are wanted on Podman (the one-line adapter fix, then the corpus again), or the Podman machine settings change.
