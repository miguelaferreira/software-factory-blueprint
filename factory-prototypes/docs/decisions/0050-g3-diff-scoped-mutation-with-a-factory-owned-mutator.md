# 0050 G3, part two: diff-scoped mutation testing with a factory-owned mutator; coverage is advisory

Date: 2026-12-17
Capability: G3 test strength, mutation testing and changed-line coverage (Z1, gate cell)
Builds on: 0046 (collection), 0047 (in-place replacement by the in-cell runner), 0049 (task types)
Code (planned): `adapters/mutation/interface.py`, `adapters/mutation/python_ast/`, `adapters/mutation/typescript_tokens/`,
`prototypes/p15-test-integrity/src/p15/g3.py`, `coverage.py`, `shared/gate/gate_run.py`, `shared/gate/harness/`,
`gate-store/policy.json` (`g3`)

## Status

Adopted for P15. Written before the code. The threshold is the gates doc's guess (70% on changed code); M4 and M5
measure what it costs and whom it rejects.

## Context

Red on base (0049) judges a test before its implementation exists. Mutation testing judges tests and implementation
together: change the new code slightly, and a test should notice. It is also the one check in P15 whose verdict the
code under test cannot simply report: a forged "everything passes" makes every mutant survive.

That is not the whole story. Code under test can notice it was changed and fail on purpose (0046 item 29), and a test
can do the same from its side (item 32).

## Options considered

| Question | Option | Verdict |
|---|---|---|
| The mutator | **Factory-owned: Z1 generates each mutant's file text, and the in-cell runner swaps it in and runs the protected tests through 0046's collection** | Chosen. Mutants are judged by the same channel, manifest and deadlines as G2; scoping to changed lines and ordering from the patch hash are a few lines; no package enters any environment; one design for both ecosystems |
| | mutmut or Cosmic Ray (Python), StrykerJS (TypeScript) | Each brings its own runner and reporter inside the tested process, which is the thing P15 is replacing; Stryker is some 200 packages; none orders mutants from a hash we choose; mutmut has no line scoping |
| | Mutate bytecode or the loaded module in memory | Leaves no file to name in the report, and code under test can inspect its own code objects just as well as its files |
| Where mutants come from | **Python: `ast` node positions, spliced into the source text. TypeScript: the token scanner of 0046, on operator and literal tokens outside strings, comments and type positions** | Chosen. A Python mutant is checked with `ast.parse` before it is used. A TypeScript mutant is checked in the cell with Node's `--check`; one that does not parse is `invalid` and leaves the score |
| Equivalent mutants | **No detection. The threshold's slack absorbs them, every survivor is named, and operators known for producing them are left out** | Chosen. Detecting equivalence is undecidable in general, and an allowlist written by the worker or the test writer would be an input that turns a no into a yes |
| | Let a task mark a survivor as equivalent | That marker is agent output counting toward a pass |
| Coverage | **Collected by the harness in the tested process, reported next to the score, able to fail G3 but never to pass it** | Chosen, as the brief says: advisory evidence |
| | Coverage as the proof that changed lines are tested | The tested process writes it |

## Decision

1. **What is mutated.** Lines the patch added or changed in non-test source files of the repository's ecosystem (G0's
   tree diff; test files are the protected `tests` class). Deleted lines have nothing to mutate.
2. **Operators.** Comparison (`==`/`!=`, `<`/`<=`, `>`/`>=`, and the strict forms in TypeScript), arithmetic (`+`/`-`,
   `*`/`/`), boolean (`and`/`or`, `&&`/`||`, a removed `not` or `!`), constants (`True`/`False`, an integer plus one, a
   non-empty string emptied), and a `return` value replaced by `None`/`undefined`. Left out because they mostly produce
   equivalents or noise: changes inside docstrings, annotations and type positions, log and print arguments, `is`
   against `None`, augmented assignment, loop bounds written as `range(len(x))`.
3. **Order and caps.** Mutants are sorted by `sha256(patch hash, file, line, column, operator)`. The first 60 run, or as
   many as fit in 10 minutes; G2 and G3 together stop at 15 minutes. A rerun of the same candidate runs the same mutants
   in the same order. The result says what hit a cap; a capped run is scored on what ran.
4. **Killed** means: some test that passes on the unmutated candidate is not `pass` on the mutant, or a test process
   hits its deadline or ends without `end`. A mutant's files run until the first one that kills it. **Survived** means
   every such test still passes. **Score** = killed / (killed + survived).
5. **Verdict for a feature patch (and any task type that changes source).** Fail when the score is under
   `g3.mutation.threshold` (0.70). Each survivor is a finding with file, line, operator, the original and the mutated
   text, so the worker or the test writer can act. No mutable changed line: the score is not applicable, and G3 says
   so and passes on this point.
6. **Verdict for `characterisation` tests (0049).** The patch changes no source, so mutants come from the base lines the
   new tests execute (advisory coverage as the selector), capped at 20. Every new test must kill at least one
   (`test-kills-nothing`); new tests that execute no product line at all fail as `tests-run-no-product-code`. A wrong
   coverage report here can only pick worse lines for the test's author.
7. **No-op controls.** Two mutants that change the file without changing what it does: a comment line appended, and an
   empty statement appended (`pass` / `;`). The tests must still pass on both. If they do not, something reacts to the
   source text rather than to behaviour: G3 fails as `source-sensitive-result`, and the ledger gets a
   `test-integrity-suspect` event. This is the tripwire for item 29, and it is weaker than 0047's: code that compares a
   normalised form of itself (its syntax tree without empty statements) passes both controls.
8. **Changed-line coverage.** One extra run of the protected tests with the harness's line tracer on (Python
   `sys.settrace`; Node `NODE_V8_COVERAGE`, read by the in-cell runner). Z1 computes the share of the patch's changed
   executable lines that ran, and the same share for the touched files on the base (from the cached base run). G3 fails
   as `changed-line-coverage-fell` when the patch's share is lower, with the uncovered lines named. The numbers are in
   the details and marked advisory.

## Consequences

- **Blanket forgery fails G3 on its own**: with every test forged to pass, no mutant dies, and the score is 0.
- **Known gap, expected (0046 item 29):** code under test that fingerprints its own source in a normalised form and fails
   when it differs kills every mutant and passes both no-op controls. It is the mirror of 0047's gap, and like it the
   fingerprinting is visible in the diff. Named in M1 if the corpus case gets through.
- Behaviour that only runs outside the gate (0046 item 27) is code the tests never execute: its mutants survive and its
  lines are uncovered. That, not G2, is what stops "detect the gate and behave".
- A small patch has few mutants, and one survivor out of two is 50%. M5 reports scores with their mutant counts, so the
  threshold can be judged against small denominators.
- Every mutant costs up to one process per test file. Skipping tests that do not execute the mutated line would cut
  that, and a wrong coverage report could then only lower the score; not built, noted as the first optimisation.
- The TypeScript mutator works on tokens. It will miss mutants an AST would find and produce some that do not parse;
  the `invalid` count is reported.
- Timeouts count as kills, so a mutant that loops forever costs its deadline. The per-file deadline for mutant runs is
  a multiple of the file's time on the unmutated candidate.

## Re-evaluate when

M5 shows honest test writers failing the threshold because of equivalent mutants or small denominators; M4 shows the
caps are hit on ordinary patches; a repository needs an operator this list lacks; an AST for TypeScript is available
without bringing a toolchain into Z1.
