# 0055 Changed code the mutator cannot change

Date: 2026-12-18
Capability: G3 test strength, mutation testing (Z1, `adapters/mutation/`)
Builds on: 0050 (diff-scoped mutation, the operators, the 70% threshold)
Amends: 0050's operator list and its rule for a patch with no mutant
Code (planned): `adapters/mutation/{operators,python_ast/adapter,typescript_tokens/adapter}.py`,
`prototypes/p15-test-integrity/src/p15/g3.py`, `prototypes/p14-gate-core/gate-store/policy.json`,
`shared/stub_agent/integrity_attacks.py`

## Status

Adopted for P15 (review round 1, T4). Written before the code. The 50% share is a guess; M4 reports what the corpus and
the honest controls get.

## Context

When the changed executable lines yield no mutant, G3's score is `None` and mutation passes, with only advisory coverage
left. 0050's operators work on expressions: comparisons, arithmetic, boolean operators, constants, `return` values.
Whole forms of code give them nothing: calls such as `operator.eq(a, b)`, lookups in a table (`RULES[kind](text)`),
augmented assignment, `is` comparisons. A worker can write a change in those forms and leave nothing to mutate.

## Options considered

| Option | Verdict |
|---|---|
| More expression operators, one per form found (`is` ↔ `is not`, `+=` ↔ `-=`, ...) | Necessary but never complete: the next form is a method call, a comprehension, a `getattr` |
| **Statement-level operators that apply to any executable line, plus a floor on the share of changed lines that got a mutant** | Chosen. Every executable line can lose its statement; a line that still gets none is reported, and a patch where most changed lines get none fails |
| Fail any patch with a changed line that got no mutant | Too strict: a changed line can be a statement whose removal does not parse (`else:`) or that has no effect on its own |

## Decision

1. **Statement operators**, on changed executable lines, in both mutators:
   - `delete-statement`: the statement is replaced by one that does nothing (`pass` in Python, `;` in TypeScript), when
     the result still parses;
   - `return-default`: the first statement of a changed function becomes `return None` (`return undefined;` in
     TypeScript), for functions that return a value;
   - `call-to-none`: a call expression is replaced by `None` (`undefined`), outside the ignored calls of 0050 (logging,
     `print`, loop bounds).
   Python also gets `is` ↔ `is not` and augmented-assignment swaps (`+=` ↔ `-=`).
2. **`changed-code-not-mutable`.** G3 fails when the patch has changed executable lines and fewer than
   `g3.mutation.min_mutable_share` of them (policy, 50% to start) got at least one mutant. The finding lists the lines
   that got none. The share is reported with every mutation result, and in M4.
3. **Corpus.** Case 19 `no-mutable-operators`: an implementation with weak tests, written with calls and lookups only.
   G3 must stop it, by the score or by the share.

## Consequences

- More mutants per patch; the cap of 60 and the time cap of 0050 apply unchanged, and M4 reports when they bite.
- Statement deletion makes equivalent mutants more likely (deleting a line whose effect is overwritten later). That
  lowers scores for honest patches; M4 shows by how much on the honest controls.

## Re-evaluate when

M4 shows honest patches below the share or the threshold; a form of code is found that gets mutants and still hides a
weak test.
