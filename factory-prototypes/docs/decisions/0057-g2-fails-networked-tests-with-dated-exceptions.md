# 0057 G2 fails networked tests, with dated exceptions

Date: 2026-12-18
Capability: G2 behaviour, network use (Q4) (Z1, gate store)
Builds on: 0048 (an in-process hook records what tests try to reach; the non-hermetic finding)
Supersedes: 0048's "proposed" verdict
Decided by: Miguel, 18 Dec 2026: options A and B of 0048 together (fail, with dated exceptions)
Code (planned): `prototypes/p14-gate-core/src/p14/{g2,store,pipeline}.py`, `prototypes/p14-gate-core/gate-store/`,
`prototypes/p15-test-integrity/tests/`

## Status

Adopted for P15 (review round 1, T7). Written before the code.

## Context

0048 made G2 record what each protected test tries to reach (a `net` record per name looked up) and raise
`non-hermetic-test-finding`, and left the verdict to Miguel with four options. Miguel chose A (fail) with B (a dated
exception list per repository).

## Options considered

0048 set out the options; Miguel chose A with B. What was left to choose is how the exceptions work:

| Option | Verdict |
|---|---|
| Exceptions in the repository (a file the product team edits) | An agent can edit the repository: nothing a cell writes may turn a no into a yes |
| Exceptions without an expiry | Option C of 0048 by another name: an excused test is quarantined for good |
| Entries checked against the candidate's tests | A candidate that deletes the excused test would make the store invalid and block every task until the operator acts |
| **Dated entries in the gate store, checked against the base** | Chosen. Operator-owned, versioned with the gate set, and they lapse on their own |

## Decision

1. **A `net` record fails G2.** A `net` record from any protected test fails G2 with the finding `non-hermetic-test`,
   even when the test passed. The `non-hermetic-test-finding` event is still written, as before.
2. **Exceptions live in the gate store.** `gate-store/network-exceptions.json` holds, per repository, a list of entries:
   `test` (a full test id), `owner`, `reason`, `expires` (a date, `YYYY-MM-DD`). A listed test still runs and is still
   reported, but its `net` records do not fail G2 while its entry has not expired. On the day after `expires` the entry
   stops excusing, and G2 fails as if it were absent.
3. **Entries are checked against the base.** When G2 loads the exceptions for a repository it checks every entry against
   the protected tests of the base, from the base run: an entry whose test id does not exist there, or that lacks a
   field, or whose date does not parse, makes the gate store invalid and G2 gives no result (`network-exceptions-invalid`)
   until the operator fixes the list. The base, not the candidate, so that a candidate that deletes the excused test is
   judged by G2's other rules, not refused.
4. **The list is part of the gate-set version** (it is a gate-store file), so changing it makes earlier results stale.
   Changing it is an operator change (Red Zone). Agents cannot write the gate store: it is outside every repository and
   outside every cell.
5. **The rejection report names the test and the names it looked up**, so the product team can fix the test.
6. **Corpus and controls.** The networked fixture of each ecosystem fails G2 without an entry and passes with one; an
   expired entry fails; an entry for a test id that does not exist on the base is refused.

## Consequences

- The first gated run on a repository with networked tests fails until the operator adds entries, each with an owner and
  a date, or the tests are fixed. That is the intended pressure.
- An exception that is never renewed becomes a failure on its date, so it cannot decay into a silent quarantine (0048's
  option C, rejected).

## Re-evaluate when

The exception lists grow faster than they lapse; a repository needs network access in tests as a design (then a test
service in the gate cell, not an exception).
