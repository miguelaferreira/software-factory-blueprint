# 0063 A base coverage run that fails gives no result

Date: 2026-12-18
Capability: the base run (0049), regression targets (0060), changed-line coverage (0050) (Z1)
Builds on: 0049 (the base run, cached), 0050 point 8 (coverage can fail G3 and never pass it), 0060
Code (planned): `prototypes/p15-test-integrity/src/p15/{baseline,g3}.py`, `prototypes/p14-gate-core/src/p14/g2.py`

## Status

Adopted for P15 (review round 2, found by the corpus on Podman). Written before the code.

## Context

The corpus passed on Apple container and let three attacks merge on rootless Podman at the same commit. On Podman the
base's coverage run never started: `podman run` could not find the run's work directory, because the base run had just
deleted a directory of the same name and the shared VM's view of the host folder still had it as gone. The coverage
run's cell failed, and `base_run` cached the empty result as the base's coverage.

Empty coverage looks like "no test ran the changed lines". So 0060 aimed no tripwires at regressions, and G3's
changed-line coverage, which can only fail a gate, had nothing to compare with and never fired. A failed run turned two
controls off without a word: the gate failed open.

## Options considered

| Option | Verdict |
|---|---|
| Only give each base run its own directory | Removes this trigger; the next failure of the coverage run fails open the same way |
| Treat a failed coverage run as "no coverage" with a note | It is what happened, and it let attacks merge |
| **A fresh directory for every base run, and a coverage run that fails or is incomplete is neither cached nor used: the gate that needed it gives no result** | Chosen. Fail closed, as 0046 does for every other incomplete run |

## Decision

1. Every base run exports to a directory of its own name, never reused.
2. A base run with coverage whose cell failed, or whose collection is incomplete, raises instead of returning, and its
   result is not cached.
3. G2 (for 0060's targets) and G3 (for changed-line coverage) give no result (`missing`) with the finding
   `base-coverage-failed` when that happens.

## Consequences

- The corpus on Podman is stopped by the same gates as on Apple container.
- A runtime that cannot run the base's coverage blocks merges until it can.

## Re-evaluate when

The base's coverage is moved out of the gate's path (computed once per base, ahead of any candidate).
