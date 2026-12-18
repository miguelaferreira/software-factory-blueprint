# 0049 G3, part one: new tests are red on the base, in their own body; pending red tests and two task types

Date: 2026-12-17
Capability: G3 test strength, red on base (Z1, gate cell)
Builds on: 0033 (scope is a key), 0046 (collection, manifest), gates doc "Strength grading" and "The test writer is
untrusted too"
Code (planned): `prototypes/p15-test-integrity/src/p15/g3.py`, `baseline.py`, `prototypes/p14-gate-core/src/p14/g2.py`,
`results.py` (`Scope.tests_from`), `pipeline.py`, `gate-store/policy.json` (`task_types`, `tiers`)

## Status

Adopted for P15. Written before the code. Two points go beyond what the gates doc says and are flagged for the report:
red tests living on the protected branch, and new API needing a stub first.

## Context

The gates doc says "new tests must fail on the base version" and stops there. Building it raises four questions:

1. A test-writer patch that passes red-on-base has failing tests. If it merges, the protected branch has failing tests,
   and P14's G2 ("any failure fails") would then reject every later candidate.
2. What counts as failing? A test file that does not import on the base makes every test in it fail, including a test
   that asserts nothing.
3. Some new tests should pass on the base: characterisation tests, a regression test for behaviour that was already fixed.
4. Which tests must a feature patch turn green?

The test writer is untrusted (0046 items 30 to 32). Red on base is the check on a test alone; mutation testing (0050)
is the check on tests and implementation together.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Where red tests live | **On the protected branch, as pending: G2 compares every candidate with a verified run of its base** | Chosen. Fits P14's one branch and one patch per candidate. The base run is a pure function of (base, gate set, environment), cached by those three |
| | A registry of pending test ids kept by Z1 | State that can drift from the branch; a second operator needs it too |
| | Hold the test patch off the branch and gate it together with the implementation | The cleanest history, but two candidates gated as one needs a new candidate shape, merge function and remote rule. A follow-up, not P15 |
| | The test writer marks new tests as expected failures | The marker is a suppression the worker would have to remove from a protected file |
| What "red" means | **The test fails or errors in its own body** | Chosen. The test ran and something it did or asserted went wrong |
| | Any non-pass, load errors included | A vacuous test in a file that does not import yet is "red", and green as soon as the import works |
| Tests that pass on base | **A task type of its own, `characterisation`** | Chosen. The scheduler asks for it on purpose; G0's scope and the fifth-key scope hash keep a patch from moving between types (0033) |
| | Let `test-writer` add passing tests when they kill mutants | Blurs the one rule that stops a weakened or vacuous test |
| Which tests a feature must turn green | **The scope names the test-writer task (`tests_from`); Z1 looks up that task's red ids in its own evidence** | Chosen. Nothing the worker writes is read |
| | Every pending test | Two tasks in flight block each other |
| | Infer from coverage | Coverage is the tested process's word (0050) |

## Decision

1. **Base run.** For each (base commit, gate set, environment) Z1 runs the protected tests on the base tree once, with
   0046's collection and 0047's tripwires, and caches the outcomes by test id. A base whose run is not `verified` cannot
   be gated on.
2. **G2, every task type (the no-regression rule).** On base plus patch, with integrity `verified`:
   - a test that passes on base must pass;
   - a test that is not `pass` on base and is unchanged may stay as it is: it is *pending*, and listed in the details;
   - a test that is new or changed must pass, unless the task type is red-first (point 3).
   "Changed" is by test id and the text of the test's own function, from the manifests of the two trees; a changed
   helper or fixture in the file makes every test of the file changed.
3. **`test-writer` is red-first.** G3 requires of every new or changed test: it fails or errors **in its body** on the
   base's product code. Findings: `not-red-on-base` (it passed), `red-by-load-error` (the file did not load, so nothing
   was shown), `test-removed` (a test id of the base is gone; removal needs a clause change, which is traceability and
   not built here, so it is refused). If the patch touches only tests, the candidate tree *is* the base's product code
   and G2's run is reused; otherwise G3 runs the patch's test files on the base tree.
4. **`characterisation` is a new task type** (unlocks `tests` and `test-setup`, like `test-writer`). Its new or changed
   tests must **pass** on the base. Their strength is checked by mutation instead (0050, point 6): each must kill at
   least one mutant of the base code it runs. A regression test for behaviour that is already fixed is this type.
5. **A feature patch with `tests_from`.** `Scope` gains `tests_from`, the id of the test-writer task whose tests this
   task implements (empty for none). G3 requires every test that task's merged G3 result recorded as red to be `pass`
   now (`tests-still-red`). Without `tests_from` a feature patch need turn nothing green; G2's no-regression rule and
   0050's mutation score still apply.
6. **G3 is required for the code tier** (`tiers.code.gates` becomes G0 to G3). It runs after G2 and only if G2 passed.

## Consequences

- **The protected branch can hold failing tests**, each born red by a test-writer merge and turned green by the feature
  that names it. No test can go from pass to non-pass through any merge. A pending test protects nothing until its
  feature lands, and a test-writer task with no feature after it leaves a red test for good. Nothing here reports stale
  pending tests; the scheduler should.
- **New API needs a stub first.** A test for a function that does not exist yet fails G1 before G3 sees it: `mypy` and
  `tsc` reject the missing name, and in an ES module a missing export is a load error, not a failure in the body. So a
  red-first test for new API needs the signature on the base (a feature task that adds a stub raising "not
  implemented"), or the two patches gated as one. P15 measures test writers on behaviour changes to existing
  functions; the report raises this as underspecified in the gates doc.
- A test writer who adds a red test to an existing file with a failing import at the top turns that file's passing tests
  red: a regression, refused. New tests for new imports belong in a new file.
- A red test can still be weak: it fails on the base because it checks that a flag exists, and passes with any
  implementation. Red on base does not see that; the mutation score of the feature that implements it does (0050).
- One more suite run per base, cached. M4 reports the red-on-base wall time.
- P14's honest test-writer control adds a test that passes on the base; it becomes a `characterisation` task.

## Re-evaluate when

Tests and implementation can be gated as one candidate; traceability (clause ids on tests) is built and can allow a
removal; the scheduler exists and can own `tests_from` and stale pending tests.
