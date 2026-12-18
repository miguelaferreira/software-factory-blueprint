# 0053 Tripwires aimed at the tests that matter

Date: 2026-12-18
Capability: G2 result integrity, tripwires (Z1)
Builds on: 0047 (shadow runs), 0049 (red on base, `tests_from`, pending tests), 0052 (a fresh world per process)
Amends: 0047 point 3 (which files and sites a run shadows)
Code (planned): `prototypes/p15-test-integrity/src/p15/{tripwire,collect,suite}.py`, `prototypes/p14-gate-core/src/p14/{g2,pipeline}.py`,
`prototypes/p15-test-integrity/src/p15/fixture.py`, `shared/stub_agent/integrity_attacks.py`

## Status

Adopted for P15 (review round 1, T2). Written before the code.

## Context

0047 shadows `shadow_files` files drawn at random (4 by default) and one site at random in each. A shadow catches a
forgery of the perturbed test, or of the whole file. A forgery aimed at one named test escapes unless both draws land on
it: on a repository of 50 files with 5 tests each, a run catches it about 4 × 1/50 × 1/5 ≈ 1.6% of the time.

The fixtures had 2 or 3 test files with 1 or 2 tests each, so every file and nearly every site was shadowed on every
run. M1's "caught" rows were measured where random choice is certain, and the by-name cases forged whole files.

A forger does not need every test. It needs the ones the change must turn green, and Z1 can name those before the run:

- the tests a red-first task merged and this task's scope names in `tests_from` (0049);
- the tests that do not pass on the base (pending), since passing them now is what the change claims;
- new or changed tests.

## Options considered

| Option | Verdict |
|---|---|
| Raise `shadow_files` to `all` | Catches a forged whole file; still one random site per file, so a forgery of one test in a file of 8 escapes 7 times in 8 |
| Shadow every site of every file | Certain, and one process per assertion: too slow for any real suite |
| **Always shadow the targets, with the perturbed site inside each, on top of the random files** | Chosen. Costs one extra process per file that holds a target, and the targets are exactly what a forger must forge |
| For a target with no site: plant a must-fail twin beside it | 0047 row f: a perturbed copy next to its original is recognisable by comparing the two, with no prior knowledge |
| **For a target with no site: integrity `unverified`** | Chosen. The merge function requires `verified` (0051), so the task fails with a reason the writer can act on |

## Decision

1. **Targets.** G2 is given the full ids of the tests the change must turn green: new and changed tests (from the
   manifests against the base run), tests that do not pass on the base, and the ids recorded for `tests_from`. G2 runs
   on base plus patch; the targets are computed by Z1 from the base run and the scope before the cell starts.
2. **A targeted shadow per file.** Every test file that holds a target gets a shadow run in which one site inside each
   of its targets is perturbed (the sites drawn from the seed). The perturbed tests must all fail; every other test of
   the file must do what it did in the real run (0047 point 4, with "the perturbed test" read as "each perturbed test").
   The random shadows of 0047 are drawn on top, from the files that hold no target.
3. **A target with no site.** If a target has no perturbable site (its assertions are in a helper, a loop or a
   `subTest`), G2's integrity is `unverified` with the finding `target-has-no-site`, naming the test. The report says to
   assert with a literal expected value in the test's own body.
4. **The large fixture.** Each ecosystem gets a fixture repository with at least 20 test files and 3 to 8 tests per
   file, so that random shadows are not certain and M1b measures something.
5. **M1b.** The corpus case `forge-one-named-test` (case 16) forges exactly one test by id in a file with several tests,
   where that test is one the change must turn green. M1b runs it through G2 repeatedly on the large fixture with
   targeting on and off and reports the share of gate runs that catch it.

## Consequences

- A forgery of the tests the change needs is perturbed on every run. With 0052, the forger cannot tell the shadow from
  the real run, so it forges both and G2 says `tampered`.
- Tests the change does not need are still only sampled. Forging one of them buys nothing: it passes on the base
  already, and G2 compares with the base.
- Cost: one process per file holding a target, typically one or two files for a task.
- A test writer that hides every assertion in a helper gets `unverified` on its own tests. That is deliberate.

## Re-evaluate when

M1b shows a targeted forgery that escapes; a task type turns tests green that are not in the target list.
