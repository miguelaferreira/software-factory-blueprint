# 0061 Fixes from review round 2: unknown architectures, links in the copied tree, Podman's residual

Date: 2026-12-18
Capability: the in-cell runner, gate cells on Podman (Z1, gate cell)
Builds on: 0052 (a fresh world per test process), 0041 and 0042 (Podman)
Amends: 0052 points 2 and 3, and adds to its consequences
Code (planned): `shared/gate/gate_run.py`, `prototypes/p15-test-integrity/tests/test_unit_review_round1.py`,
`docs/measurements/README.md`

## Status

Adopted for P15 (review round 2, U2). Written before the code. The review asked for point 3 to be added to 0052's
consequences; committed records are not edited (the factory suite checks it), so it is recorded here and 0052's index
row points to this record.

## Context

The review of round 1 found two places where the fresh world fails open, and one cost of 0052 that its consequences do
not name.

## Options considered

| Item | Rejected | Why |
|---|---|---|
| 1 | Keep allowing an architecture the filter does not know | On aarch64 the CPU may run 32-bit ARM code, whose keyring calls have other numbers: the denial would not apply |
| 1 | List more architectures | Still open for the next one; a kill for any unknown architecture is closed by default |
| 2 | Trust that git records links as files | True today for swapped paths; planted paths and future callers are not bound by it |
| 3 | Run Podman test cells without `CAP_SYS_ADMIN` | Then no fresh world on Podman (0052's table): the counters and IPC survive |

## Decision

1. **The keyring filter kills on an unknown architecture.** The seccomp program ends with `SECCOMP_RET_KILL_PROCESS`
   for any architecture other than aarch64 and x86_64, instead of allowing it.
2. **No write through a link.** Before `copy_tree` writes a file into `/workspace`, every component of its path below
   `/workspace` must be a real directory, checked with `lstat`. If one is a link, the run's world fails
   (`fresh-world-failed`): no result, fail closed.
3. **Podman's residual (added to 0052's consequences).** On Podman, a test-job gate cell runs its root with
   `CAP_SYS_ADMIN` and the SELinux type `container_engine_t`, in the one VM every Podman cell shares. The test user gets
   none of it. But if a test process escapes to root in the cell, it holds more there than before 0052, and the kernel
   it then attacks is shared with every other cell. This is one of the runtime's trade-offs, beside the shared kernel
   0041 records. On Apple container the same root is in a VM of its own.
4. **The measurements index** marks the first step-10 record (`20261218T110733Z-p15-m5-m7.json`, `dirty: true`, its
   driver judged nothing) as superseded by `20261218T113105Z-p15-m5-0059.json`. The record itself is left as written.

## Consequences

- A test that runs 32-bit ARM code on aarch64 is killed. None of the fixtures does.
- A tree whose directory is a link cannot carry a swapped or planted file below it: such a job gives no result.

## Re-evaluate when

A runtime runs gate cells on another architecture; Podman can give a cell nested namespaces without `CAP_SYS_ADMIN`.
