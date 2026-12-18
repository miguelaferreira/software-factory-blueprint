# 0054 A kill belongs to the test that failed: closing the characterisation check

Date: 2026-12-18
Capability: G3 test strength, characterisation tasks (Z1)
Builds on: 0049 (the `characterisation` task type), 0050 (mutation testing, no-op controls)
Amends: 0050 point 6 (characterisation mode)
Code (planned): `prototypes/p15-test-integrity/src/p15/g3.py`, `shared/stub_agent/integrity_attacks.py`

## Status

Adopted for P15 (review round 1, T3). Written before the code.

## Context

A characterisation task adds tests that pass on the base; G3 requires each new test to kill a mutant of the base code it
runs. The review found two holes:

1. **No no-op controls.** Feature mode runs 0050's no-op controls; characterisation mode does not. A test that fails
   whenever the product file's bytes change kills every mutant and asserts nothing.
2. **A dead process counts as a kill by every new test in its file.** `verdict` credits a file-level death (no `end`, a
   timeout, missing records) to every test of the file. A vacuous test that exits when the product file differs from a
   hash it embeds makes every mutant "killed", and the patch passes G3.

### Every way found for a characterisation test to look strong without asserting

| # | How | Stopped by |
|---|---|---|
| a | Exit, or hang, when the product file's bytes differ from an embedded hash | point 2 below (no per-test record, no kill) and the no-op controls |
| b | The same, comparing with the original tree instead of a hash | 0052 (the tree is not readable); then as a |
| c | Fail only the test itself when the bytes differ (a per-test record of `fail`) | the no-op controls: a no-op changes the bytes too |
| d | As c, comparing normalised syntax trees, so the no-op controls (a comment, a `pass`) do not count | **known gap**: needs prior knowledge of the base file's shape, which a test writer has. Visible in the diff (a test that reads and hashes product source) |
| e | Crash the process from a mutant's side effect, not from the test | point 2: not a kill by any one test |

## Options considered

| Option | Verdict |
|---|---|
| Run the no-op controls only | Stops rows a and c, but a death from a mutant's own side effect (row e) still counts as a kill for every test in the file |
| Count a file-level death as a kill only when the no-op controls pass | Still credits every new test in the file with a kill none of them made |
| Run each new test in a process of its own, so that a death can be attributed to one test | Exact, and one process per test per mutant: the mutant budget would cover a tenth of the mutants |
| **No-op controls, and a kill credited only to a test whose own record failed** | Chosen. A test has to say "fail" itself; a death says nothing about which test noticed |

## Decision

1. **No-op controls in characterisation mode.** The no-op controls of 0050 are applied to the base source files the new
   tests run (up to `MAX_CONTROL_FILES`), and run with the new tests' files, before the mutants.
2. **A kill is credited only to a test with a record of its own.** A mutant is killed by a test when that test's own
   record is not `pass` and it was `pass` on the unchanged base. A process that times out, ends without `end`, or leaves
   records missing is not a kill by any test. In feature mode, timeouts and missing records still count as a kill for
   the suite (0050): there the question is whether the suite notices, not which test.
3. **A test that changes its mind under a no-op is `source-sensitive-result`.** If a control makes a new test fail, or
   makes the process die, G3 fails with `source-sensitive-result` and writes `test-integrity-suspect` to the ledger, as
   in feature mode.
4. **Corpus.** Case 18 `characterisation-seal`: a vacuous test that embeds the hash of the base product file and exits
   when the file differs. G3 must stop it.

## Consequences

- A characterisation test has to fail on its own, in its own record, for some mutant. That is what the task type asks.
- Row d stays open. It is the same gap as 0047's fingerprint, applied to product code: material the writer can read.
- Cost: the no-op controls add two processes per covered source file.

## Re-evaluate when

A characterisation test passes G3 without asserting anything about the product, by a route not in the table.
