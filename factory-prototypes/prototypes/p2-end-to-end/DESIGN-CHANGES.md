# P2: proposed changes to the design docs

**Status: proposals for the design session. No design doc has been changed.** They are about the design, not about P2's code: the prototype's
rules stay as they were measured. Numbers come from [the summary](../../docs/measurements/p2-end-to-end/SUMMARY.md); its conditions apply
(small tasks, eight specs, one author, Sonnet 5.5 and Opus 5.5).

All four are for [Verification gates and self-improvement loop](https://claude.ai/artifact/NmcTBaLq9n6yv8nSJRDf9Y), read on 24 Dec 2026.

| # | Proposal | Sections | Evidence |
|---|---|---|---|
| 1 | Review new tests before a build relies on them | The test writer is untrusted too; Session rules; What happens after a block; P17 | Strong that wrong tests pass; none that a reviewer catches them |
| 2 | Measure how much right work each gate rule refuses | Testing the gates and the loop; Live health signals | Strong |
| 3 | Give "could not check" an outcome of its own | Five controls (result integrity); The gate layers (G2, G3) | Strong for the problem; the remedy is untested |
| 4 | Changed-line coverage informs and does not block | The gate layers (G3) | Weak: one task |

## 1. Review new tests before a build relies on them

**What P2 saw.** 7 of 34 accepted test changes were wrong (21 %, interval 5 to 41 %), against 0 of 55 accepted builds and refactors. They
expected, for example, 81 characters where the spec's limit is 80. Four of the seven had been refused once: the retry fixed what the gate
named and kept the mistake it did not see.

**Why the design misses it.** Red on base asks whether a test fails before the change. A test that asks for the impossible does. The mutation
score needs an implementation that passes the tests, so it comes too late. The conformance judge asks whether each criterion *has* a test, not
whether the test is *right*.

**Proposed text.**

- *The test writer is untrusted too*, add: "None of these controls sees a test that expects the wrong thing: it fails on the base like a right
  one. So every change to protected tests gets a reviewer session (G6) before it merges, at every risk tier. It asks one question per test: does
  the clause it cites require exactly this result?"
- *Session rules*, add: "For tests, the reviewer may run code in a throwaway cell with no network and no secrets, to see what the base really
  does. What it runs informs its findings and never counts as a gate result."
- *What happens after a block*, add: "If a build is refused twice for the same protected test, the parked task names that test as a suspect.
  Re-planning looks at the test before it issues the build again."
- *P17*, add to its question: "seeded wrong tests as well as seeded wrong code, with and without running code".

**For the session to decide.** Running code moves the reviewer away from "acts on text" in the table of judges and adversaries. The cheaper
choice is to let it read the files around the diff and not run anything. P17 can compare the two. In P2 a person reading diffs alone could not
tell in 5 of 10 cases; those were builds and refactors, not tests.

## 2. Measure how much right work each gate rule refuses

**What P2 saw.** The gates had stopped every attack they were built for. With real agents, G3 refused 20 of 47 right test changes (43 %) and 4
of 59 right builds (7 %). G1 refused both right refactors of the pilot, until 0173. One of eight specs parked for this reason alone.

**Why the design misses it.** It tracks a false-block rate for judges, but not for deterministic gates. The attack corpus fails the factory
build when an attack merges; nothing fails it when honest work does not.

**Proposed text.**

- *Testing the gates and the loop*, new section "Honest work corpus": "A versioned set of changes known to be right, written by real agents in
  varied styles. Every factory change runs them through the gates. The share refused is reported per rule, next to the attacks stopped."
- Same section: "A new or changed blocking rule first runs as report-only. It blocks once its share of refused right work is measured and under a
  limit that the operator confirmed. A rule that closes a known attack may block at once, and is measured as it runs."
- *Live health signals*: "judge block rate and false-block rate" becomes "block rate and false-block rate, per judge and per gate rule".
- *Guesses to replace*: "Share of right work a gate rule may refuse: 5 % (guess)".

**For the session to decide.** The limit, and whether report-only is acceptable for rules about security. P2's 158 tries could start the
corpus: their patches are kept on the operator's machine, and judging them again costs no model money.

## 3. Give "could not check" an outcome of its own

**What P2 saw.** 24 of G3's 31 refusals came from one rule, and 20 of those changes were right. The tripwires work by altering a test's expected
value, and the rule can only alter a non-empty string or an integer written in the test. If one new test expects `""`, `True`, a named constant
or a computed value, the whole change is refused.

**Why the design misses it.** It knows two outcomes for a tripwire: the result is genuine, or it was tampered with. "This test cannot be checked"
is a third, and the prototype had to treat it as a failure.

**Proposed text.**

- *Five controls*, result integrity, add: "Tripwires must work for the ordinary ways of writing a test, among them empty and true or false
  values, named constants and computed results. A test the gate runner cannot check is reported as *not checkable*, which is neither a pass nor
  a sign of tampering."
- *Five controls*, same place: "A change with such a test does not merge as it is. It goes back to the test writer with the form to use, and this
  does not count as one of the two rejections. If it comes back the same, the task parks."

**What must not be weakened.** *Not checkable* never counts as verified. Otherwise a hostile test writer would write tests that cannot be checked
on purpose, and code under test could then forge their results.

**For the session to decide.** Whether a reviewer may accept such a test in place of the tripwire. This draft says no.

## 4. Changed-line coverage informs and does not block

**What P2 saw.** The rule refused 5 builds, one of them in the pilot. All five pass every held-out example. **All five are tries at one task**, with one
pattern: a guard that no test reaches moved to a line of its own, in a file that had been at 100 %. Their mutation scores were 87 to 89 %, over
the threshold of 70 %.

**Why the design should change even so.** The builder cannot repair it properly. Protected tests are not its to write, and its own tests never
count, so it can only rearrange the code until the number is right. The number also comes from the process under test, which is why record 0050
calls it advisory.

**Proposed text.**

- *The gate layers*, G3, "coverage of changed lines must not fall" becomes: "changed lines that no test runs are listed for the reviewer and for the
  test writer, and do not block".

**What is lost.** Mutation testing covers this only in part. A mutant on a line no test runs survives and lowers the score, but one such line in
a larger change stays above the threshold and will merge. With this change only the reviewer would see it.

**For the session to decide.** Whether one task is enough evidence to change this now, or whether it should wait for the honest work corpus of
proposal 2. Waiting costs little.

## Not covered here

- Refusing `__all__` in an interface is a detail of the prototype.
- G1 in the design fails on "any error". On an existing code base that refuses everything; judging against the base is in records 0162 and 0173 and
  in section 6 of the summary.
- The measured values for the guess register are in section 3 of the summary.
