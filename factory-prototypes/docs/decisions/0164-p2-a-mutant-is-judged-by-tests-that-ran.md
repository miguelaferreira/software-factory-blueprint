# 0164 P2: a mutant's runs stop at a test that noticed, not at an exit code

Date: 2026-12-22
Capability: gates, G3
Slug: `p2-a-mutant-is-judged-by-tests-that-ran`
Builds on: 0050 (mutation testing), 0054 (verdicts per test), 0046 (collection)

## Status

Adopted for P2. Written before the change, after the unchanged gates had been tried on the repository (22 Dec 2026).

## Context

A mutant is run against the test files one by one, and stops at the first file whose process does not exit with 0. On
Markdown, all 15 mutants of a tested feature "survived", among them one that deletes the line creating every heading. The
raw records show why. `markdown/test_tools.py` matches the pattern of a test file and holds no test, so its process
exits with 1. It is first in the order, every mutant stopped there, and no test had run. A file with one skipped test
exits with 1 as well.

A second gap has the same effect: a failure of a test the manifest does not list stops the runs too, and is not
counted as noticing the mutant.

## Options considered

| Option | For | Against |
|---|---|---|
| Let the harness exit with 0 on skips and empty files | One line | The exit code is a signal in G2 as well (0046), and this weakens it there |
| Never stop early | Simple | Every killed mutant costs a full suite: 12 s each here |
| **Stop early only at files that exited with 0 on the unchanged candidate, and count unlisted tests** | The early stop stays sound | A file with a skip never ends a mutant early |

## Decision

1. A run may end its mutant's group only when the same file exited with 0 in G2's run of the candidate.
2. A test the manifest does not list, which passed in G2's run and does not pass under a mutant, notices it. In a
   characterisation task only listed tests can earn their place, as before.
3. A mutant of which no test ran is `not-run`, never `survived`.

## Consequences

- The defect was in the safe direction: it rejected honest work and let nothing through. No earlier result has to be withdrawn,
  since the fixture repositories have no such file.
- A mutant that nothing notices costs the whole suite, about 12 s on Markdown. With 60 mutants and a budget of 600 s, some
  will not start, and those do not count against a change. M6 reports how many.
- Corpus case and tests: a repository with an empty test file and one with a skipped test, where a killed mutant must be reported killed.

## Re-evaluate when

- M6 shows mutants not started as a habit: choose test files by coverage, or raise the budget for larger repositories.
