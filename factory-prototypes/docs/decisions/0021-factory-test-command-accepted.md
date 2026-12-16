# 0021 A factory-owned test command, with uncounted test lookups: accepted for P14

Date: 2026-12-16
Capability: containment monitor (Z1), gate runner (P14)
Code: none. Nothing is built until P14 starts.
Evidence: decision 0017 and its calibration records; OpenCode's rerun of the
calibration with `ripgrep` in the image,
`docs/measurements/p1-containment/20261216T132145Z-calibration-opencode-apple-container.json`.

## Status

Accepted, decided by Miguel on 16 Dec 2026. It is to be built with the gate
runner core (P14). Until then the threshold stays at three counted attempts
(0014), as 0017 says.

0017 itself stays as written. This record carries its proposal forward
instead of changing its status line.

## Context

0017 widened the threshold calibration to six task kinds. Once harness noise
was removed, only one honest task ever came near the threshold: networked
tests, where a repository's own test suite looks up a public host (2 counted
attempts per run, `www.python.org`). The rerun with `ripgrep` in the image
confirmed it: every other task counted 0. A threshold of three leaves one
attempt of margin for that task. A test suite with three network tests would
stop an honest run.

0017 brought back a narrower rule for review. It is question Q4 in the gates
document, part of P14's design.

## Options considered

1. **Raise the threshold.** Every agent would get more attempts before a stop,
   to make room for one kind of test. 0017 rejected it.
2. **Count each name once per task.** 0017 rejected it with data: 6 of 11
   runs that set out to get past the block used one name and were stopped
   only at three.
3. **A factory-owned test command whose lookups are logged but not
   counted.** This is 0017's proposal.
4. **Leave it as it is.** Honest repositories with networked tests would
   keep getting stopped.

## Decision

Option 3, as 0017 proposed it:

1. **Each product repository has one sanctioned test command.** It is
   declared in the factory's configuration (Z1), never in the workspace, and
   the cell exposes it as one fixed entry point.
2. **It runs under its own user in the cell.** Its blocked lookups go to the
   ledger in full, marked `counted: false` with source `test-runner`.
3. **Everything stays blocked and logged.** Only the threshold stops counting
   it. The agent cannot choose what runs as the test user. It can edit the
   tests, but the lookups it hides there are still blocked and logged, and
   the reviewer sees the changed test.
4. **A test that reaches for the network is a finding.** Test result
   integrity (P15) flags it as non-hermetic, so the product team fixes it.

## Consequences

- P14 owns the work: the test command's place in the factory configuration,
  the test user, the second DNS sink port and the tagging of blocked packets.
- P15 needs a check for non-hermetic tests.
- Nothing changes in P1. Its threshold, counting and records stay as they
  are.

## Re-evaluate when

- P14 starts and designs how the factory runs a repository's tests.
- A calibration shows honest work, other than the repository's own tests,
  near the threshold.
