# 0058 A target that does not pass needs no tripwire

Date: 2026-12-18
Capability: G2 result integrity, tripwires (Z1)
Builds on: 0053 (targeted tripwires)
Amends: 0053 point 3 (a target with no site)
Code: `prototypes/p15-test-integrity/src/p15/collect.py` (`judge`)

## Status

Adopted for P15 (review round 1, found while building T2 and T7). Written after the first code, when the networked
fixture showed the gap; 0053 is left as committed.

## Context

0053 point 3 makes G2's integrity `unverified` when a target (a test the change must turn green) has no perturbable
site. The networked TypeScript fixture showed the rule is too wide: `homepage resolves` fails offline on the base and on
the candidate, so it is a target, and its only assertion compares with `true`, which is not a site. G2 could then never
be `verified` on that repository, whatever the change, and 0057's exceptions could not help.

A tripwire guards a pass. A target that does not pass in the real run is not claimed by the candidate: forging it to
fail gains a forger nothing, and G2 already treats it as still red (pending, or a failed new test).

## Options considered

| Option | Verdict |
|---|---|
| Keep 0053 point 3 as written | Every repository with a red test that asserts on a boolean, in a helper or in a loop is never `verified`, so it never merges |
| Drop pending tests from the targets | A pending test the change turns green is exactly what a forger forges; it must stay a target |
| **Apply point 3 only to targets that pass in the real run** | Chosen. The pass is the claim a tripwire checks; a target that fails makes no claim |

## Decision

A target with no perturbable site makes G2's integrity `unverified` (`target-has-no-site`) only when that target
passes in the real run. A target that fails, errors or is skipped is judged by G2's other rules.

## Consequences

- The networked fixtures can be `verified`, and 0057's exceptions apply to them.
- A vacuous new test that passes still has no site and still fails G2 (corpus case 18, `asserts-nothing` and
  `catches-everything`, now stopped at G2 rather than G3).

## Re-evaluate when

A forgery is found that gains something by making a target fail, or that hides a pass from the real run.
