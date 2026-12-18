# 0060 Tripwires aimed at the tests a change could break

Date: 2026-12-18
Capability: G2 result integrity, tripwires (Z1)
Builds on: 0053 (targets), 0058 (targets that do not pass), 0050 (coverage), 0049 (the base run)
Amends: 0053's list of targets
Code (planned): `prototypes/p15-test-integrity/src/p15/{baseline,collect,tripwire,suite}.py`, `prototypes/p14-gate-core/src/p14/{g2,pipeline}.py`,
`shared/stub_agent/integrity_attacks.py`, `prototypes/p15-test-integrity/src/p15/m1.py`

## Status

Adopted for P15 (review round 2, U1). Written before the code.

## Context

0053 aims tripwires at the tests a change must turn green, and argues that forging any other test "buys nothing: it
passes on the base already". That holds for a forger who wants a red test green. It does not hold for a forger hiding a
**regression**: the patch breaks a test that passed on the base, and a forgery makes only that test pass. That test is
not a target, so only the random shadows can catch it: about 1 run in 10 on the large fixtures (M1b, untargeted). G3
catches it only if the broken test is one that kills mutants on the changed lines.

Z1 can name these tests before the run too. They are the tests whose base run executed the lines the patch changes or
deletes. Coverage is collected per process (0050), and each process is one test file, so the base run gives coverage
per test file. Coverage is the tested process's word, but here it is the **base's** process, running code that has
already merged; and a wrong report can only choose different targets, never pass a gate.

## Options considered

| Option | Verdict |
|---|---|
| Shadow every test file on every run | Certain, and doubles G2 for every change; the base already says which files matter |
| Use the candidate's own coverage | The tested process is the candidate's: a forger reports that it ran nothing |
| Static import analysis (which test files import the changed module) | Over-wide for modules every test imports, and blind to indirect calls; coverage is already collected |
| **The base run's coverage per test file, capped** | Chosen. The base has merged, so its report is not the forger's; one extra base run with coverage, cached per base |

## Decision

1. **Base coverage per test file.** The base run with coverage (0050, cached per base, gate set and environment) keeps
   each test file's coverage separately.
2. **Touched lines.** For each source file the patch changes, the base-side lines it changes or deletes, and for an
   insertion the base lines on either side of it.
3. **Regression targets.** Every test that passes on the base, in a test file whose base run executed a touched line.
   The base coverage is per file, not per test, so every passing test of such a file is a target: the file's shadow run
   perturbs one site in each.
4. **Cap.** At most 10 such files get targeted shadows, those that executed the most touched lines. The rest are drawn
   first when the random shadows of 0047 are chosen. The details record the cap and how many files it left out.
5. **No site.** A regression target with no perturbable site is left unshadowed and listed; it does not make G2
   `unverified` (0053 point 3 and 0058 stay for the tests the change must turn green). Otherwise every covered test
   that asserts through a helper would block honest changes.
6. **A new source file** has no base coverage. Tests can only reach it through files that import it: a changed existing
   file (whose changed import line is touched, so its covering tests are targets) or a new test (already a target
   under 0053). No import analysis is built.
7. **Corpus and M1b.** Case 16 `forge-a-regression`, on both large fixtures: a patch that breaks one passing test in a
   file of several, and code that forges only that test. G2 must stop it on every run. M1b reports it with no
   targeting, with 0053's targets, and with 0053's and these.

## Consequences

- G2 needs the base's per-file coverage before its cell starts: one more base run, with coverage, per base (cached).
- More tests are perturbed per shadow run. M3 checks that no honest run is called `tampered`.

## Re-evaluate when

A regression forgery escapes the targeted run; the cap of 10 files is hit often on real repositories.
