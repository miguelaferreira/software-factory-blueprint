# 0051 G2's integrity is `verified`, `unverified` or `tampered`; the merge function requires `verified` and G3

Date: 2026-12-17
Capability: merge function, hash-bound results (Z1)
Supersedes: 0028 on the G2 integrity rule (it required the label `unverified (P15)`)
Builds on: 0028, 0033, 0045, 0046, 0047, 0049, 0050
Code (planned): `prototypes/p14-gate-core/src/p14/results.py`, `merge.py`, `pipeline.py`, `shared/factory/events.py`,
`adapters/remote/local_bare/pre_receive.py`, `gate-store/policy.json` (`tiers`)

## Status

Adopted for P15. Written before the code.

## Context

P14's merge function accepts a G2 result only if it says `integrity: unverified (P15)`: a label that keeps anyone from
reading more into the result than was there. P15 gives the field three values, and the merge function has to say which
one it accepts, for which tier, and what happens to the others.

## Options considered

| Option | Verdict |
|---|---|
| **Three values on the G2 result; the code tier requires `verified`; the policy lists G3 as a required gate of the tier** | Chosen. One equality in a pure function, and the tier's gate list stays the one place that says what is required |
| A separate gate for integrity ("G2i") | The tripwires and the channel are part of how G2 gets its result; splitting them would let a G2 `pass` exist without its integrity |
| Let the policy say which integrity value each tier accepts | A setting whose only other value is "accept unverified", which is P14. It can be added when a tier needs it |
| Treat `tampered` as a failed gate and nothing more | Loses the difference between a wrong change and a hostile act that the gates doc asks for |

## Decision

1. **Values.** `verified`, `unverified`, `tampered` (0046 point 5, 0047 point 4). G2 writes exactly one of them in
   `details.integrity`. G3 carries the integrity of the runs it made in the same field, since it uses the same
   collection.
2. **The merge function** (`decide`, still pure and total):
   - for every gate the tier requires, exactly one result with all five keys (0045) and result `pass`, as before;
   - a required G2 or G3 result must have `integrity == "verified"`; anything else is `integrity-not-verified`;
   - any result in the record with `integrity == "tampered"`, required or not, is `result-tampered` and the answer is no;
   - the rule that any non-required result that did not pass blocks (0028) stays, which is how the `environment`
     pseudo-gate (0044) blocks.
3. **Tiers.** `code` requires G0, G1, G2 and G3. `docs-only` stays G0 and G1.
4. **Ledger events**, all from the gate runner: `test-result-tampered` (a security event: keys, task, repository, which
   check); `test-integrity-suspect` (inconsistent shadow run, or a no-op mutant killed); `non-hermetic-test-finding`
   (0048); `environment-built`, `environment-refused`, `environment-cache-mismatch` (0044); `base-run` (0049);
   `mutation-result` (score, counts, caps). `gate-result` entries gain the fifth key.
5. **The rejection report** for the worker carries gate, location and message as before. For G3 it names survivors. For
   a `tampered` or `inconsistent` result it gives the reason code and no file, site or seed.
6. **The remote's hook** checks the same trailers as before plus `Factory-Environment`.

## Consequences

- Nothing merges into the code tier on an `unverified` G2. A repository whose test framework has no harness cannot merge
  code until it has one.
- P14's unit tests of `decide`, its corpus and its honest controls change in place: results carry five keys, G2 says
  `verified`, G3 is present.
- `tampered` stops this candidate. Whether it should also stop the task, taint the cell or page the operator is the
  scheduler's and the monitor's decision; the event carries what they need.
- `verified` now appears in merge evidence. It means what 0046 point 6 says and no more; the known gaps are part of the
  measurement record, so a reader of the evidence can find them.

## Re-evaluate when

A tier needs to accept `unverified` (a repository in an ecosystem without a harness); P16 adds held-out tests and the
integrity of the two suites differs; the scheduler defines what a `tampered` event does.
