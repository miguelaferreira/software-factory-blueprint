# 0059 Only a test whose own text changed is new or changed

Date: 2026-12-18
Capability: G2 behaviour, G3 red on base and characterisation (Z1)
Builds on: 0049 (red on base, task types), 0054 (characterisation kills), 0053 (targets)
Supersedes: 0049 point 2's last sentence ("a changed helper or fixture in the file makes every test of the file changed")
Code (planned): `prototypes/p15-test-integrity/src/p15/{baseline,g3}.py`, `prototypes/p14-gate-core/src/p14/g2.py`

## Status

Adopted for P15 (review round 1, found by step 10). Written before the code.

## Context

Step 10 gave 12 real test-writer runs (Claude Code and OpenCode, three spec clauses, two ecosystems). Seven were refused
as `not-red-on-base`, and every refusal named a test the agent had not touched. Each of those agents added its test to
an existing test file, the ordinary place for it. 0049 counts a test as changed when its own text **or the rest of its
file** changed, so the new test made its siblings "changed", and a red-first task requires every changed test to fail
on the base. The siblings pass there, as they should. Every agent that wrote its test in a new file passed.

The same rule makes characterisation (0049 point 4, 0054) require each sibling to kill a mutant of its own.

0049 had a reason for the wide rule: a changed helper, fixture or `setUp` changes what the file's other tests do. That
concern is about whether those tests still hold, which G2's no-regression rule already answers. It is not a reason to
treat them as written by this task.

## Options considered

| Option | Verdict |
|---|---|
| Keep 0049's rule | An honest test writer that adds a test to an existing file is refused. Seven of twelve real runs |
| Advise writers to use new files | Puts the gate's flaw on every writer; files split for no reason |
| Exempt siblings that pass on the base from red-first only | Fixes test-writer, leaves characterisation broken, and keeps two meanings of "changed" |
| **Two sets: tests whose own text is new or changed, and tests affected only by the rest of their file** | Chosen. Red-first and characterisation apply to the first. G2 judges the second like unchanged tests: one that passed on the base must still pass |

## Decision

1. **New or changed** means: the test id is new, or the text of the test's own function differs from the base's.
   **Affected** means: the test's own text is the same and the rest of its file changed.
2. **G3, red-first** (0049 point 3) and **characterisation** (0049 point 4, 0054) apply to new or changed tests only.
   A red-first task with no new or changed test is `no-test-change`, as before.
3. **G2.** An affected test is judged like an unchanged one: if it passed on the base it must pass; if it did not, it
   is pending. Only new or changed tests may be red in a red-first task.
4. **Targets** (0053) keep both sets: an affected test is shadowed too. It costs nothing extra, since its file is
   shadowed for the new test anyway.

## Consequences

- A test writer can add its test where it belongs. A writer that edits a shared helper so that a sibling fails is
  refused by G2 (`tests-failed`), not excused as red-first.
- The step-10 runs refused under 0049's rule are re-judged under this one from their saved hand-offs (M5).

## Re-evaluate when

A writer shows a need to make an existing test fail on purpose (that is a clause change, which needs traceability, not
this rule); a forgery is found that hides behind an affected sibling.
