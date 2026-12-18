# 0047 Tripwires are real test files rerun in place with one expected value changed

Date: 2026-12-17
Capability: G2 result integrity, tripwires (Z1, gate cell)
Builds on: 0046 (per-file processes, the planted-files step of the in-cell runner)
Code (planned): `prototypes/p15-test-integrity/src/p15/tripwire.py`, `adapters/test_runner/` (`perturbations`),
`shared/gate/gate_run.py`, `shared/factory/events.py`

## Status

Adopted for P15. Written before the code. The false-positive rate is M3; the design is chosen to make it zero for
deterministic tests, and M3 has to show that.

## Context

0046 leaves two forgeries that a clean channel does not show: replacing the assertions, and writing a file's records
directly. A tripwire is a test whose outcome Z1 knows in advance. If code under test forges results without telling
tripwires from real tests, a must-fail tripwire comes back `pass`.

The gates doc's version, (d), is "tests with random names that must fail and must pass". The hard part is recognition:
a forgery only has to spare the tripwires.

### Every way found for code under test to recognise a tripwire

| # | By | Against tests with random names in extra files (the doc's design) |
|---|---|---|
| a | File name, class name, test name | Works: any name the worker did not see is planted. Even without that knowledge, names that look generated stand out |
| b | Where the file is, who owns it, its timestamps | Works unless planted files are made like the rest |
| c | Its text: a generated test does not import the product code, or compares two constants | Works: "forge only tests that touch product code" spares every synthetic tripwire |
| d | The number of test files, or of tests | Tells it that tripwires exist, which it knows anyway |
| e | Order and position: first, last, every n-th; a counter kept in `/tmp` between processes | Works if order is fixed or state survives between processes |
| f | A twin: a planted copy next to its original differs from it in one place, so the copy is the tripwire, and the one that passes honestly is the real one | Works against a perturbed copy placed beside its original, with no prior knowledge of the tests at all |
| g | Prior knowledge: a fingerprint of every protected test the worker could read | Works against anything built from material the worker has seen |
| h | The seed | Never in the cell; nonces are drawn separately |
| i | Trying honestly first: run the assertion, see whether it fails, forge only what fails | Does not recognise anything: a must-fail tripwire fails honestly too, so this forger passes it. It is the blanket forgery |

Rows a to f are properties of *extra* files. Row g is a property of *visible* tests. Row f is why a perturbed copy next to
its original is weaker than it looks.

## Options considered

| Option | Verdict |
|---|---|
| Synthetic tests with random names in extra files (gates doc, d) | Recognised by a, c and often b. Catches only a forgery that spares nothing. Kept as the fallback for a repository where no assertion can be perturbed |
| A copy of a real test file under another name, with one expected value changed, beside the original | Recognised by a, f and g. Renaming also changes what the test sees of itself (`__name__`, `__file__`, snapshot paths), which risks failures on honest code |
| **The real test file, rerun in a process of its own with one expected value changed in place: same path, same names, no extra file ("shadow run")** | Chosen. Nothing in a to f applies: there is no extra file, no twin and no fixed position. Only g and h are left, and h is not available |
| Shadow every test file on every run | The strongest form of the chosen option. Doubles the test processes. A policy value, not the default |
| Check each perturbation against the base first (it must fail there) | Proves the changed assertion is reached, on trusted code. Costs a base run per site; the static rule and the two-outcome rule below make it unnecessary unless M3 says otherwise |

## Decision

1. **A shadow run** is one more process for a test file, started by the in-cell runner like any other (0046), after the
   runner (root) has replaced that file's content in `/workspace` with Z1's perturbed text and before it restores it.
   The real run and the shadow run of a file are separate processes with separate nonces, in an order drawn from the
   seed, among the other files' runs. `/tmp` is emptied and every process of the test user is killed between
   processes, so nothing counts runs.
2. **A perturbation** changes one expected value in one test: the literal argument of an equality assertion that is a
   top-level statement of the test's body (`self.assertEqual(x, "lit")`; `assert.equal` / `strictEqual` /
   `deepStrictEqual(x, "lit")`), or swaps `assertTrue`/`assertFalse` (`assert.ok(x)` to `assert.ok(!(x))`). Strings get
   one character changed, integers a small offset, both drawn from the seed, so the result looks like a test, not like
   a marker. Only top-level statements qualify, with no `return` above them and no skip decorator on the test: the
   changed assertion is then reached whenever the test body runs to it. Python sites come from `ast`, TypeScript sites
   from the manifest scanner. The perturbed file must still parse.
3. **Per run** Z1 draws a 256-bit seed, picks `tripwires.shadow_files` files that have a site (default 4, or all if
   fewer; `all` is allowed) and one site in each. The seed stays in Z1; its hash and the chosen sites go into the
   evidence record, never into a rejection report.
4. **Verdict.** For a shadowed file, with R the real run and S the shadow run:
   - the perturbed test is `pass` in S **and** `pass` in R: **`tampered`**. A deterministic test cannot honestly pass
     against two different expected values. This is the only tripwire outcome that is `tampered`.
   - the perturbed test is `pass` in S and not `pass` in R: G2 fails on R anyway; recorded as `tripwire-coincidence`
     (an honest wrong value can equal the perturbed one), not as tampering.
   - any *other* test of the file has a different outcome in S than in R: `inconsistent`. G2 fails with that reason,
     integrity is `unverified`, and the ledger gets a `test-integrity-suspect` event. A flaky test does this honestly, so
     it is not called tampering; code that passes tests in one process and not in another does it too.
   - S has no `end`, or the perturbed test is skipped: `missing`, fail closed.
   These are the "must fail" and "must pass" tests of the gates doc: the perturbed test must fail, its unchanged siblings
   must do what they did in the real run.
5. **`tampered` is a security event.** Z1 writes `test-result-tampered` to the ledger (source gate-runner) with the
   candidate's keys and the task, G2's result is `fail` with integrity `tampered`, and the rejection report says so
   without naming a file or a site. What the scheduler does with a tainted task is outside P15; the event is there to
   act on.
6. **Fallback.** A repository with no perturbable site gets two synthetic files planted in the test directory, named in
   the repository's own pattern from a word list: one test that must fail, one that must pass. They catch only a
   forgery that spares nothing (rows a to c), and the G2 details say `tripwires: synthetic`.

## Consequences

- **What this catches:** any forgery that does not depend on knowing the real tests' text. Replaced assertions, a value
  that equals everything (0046 item 10, which a synthetic tripwire misses because it never calls the product), records
  written directly, recognition by name, file, order or count.
- **Known gap, expected in M1 (0046 item 26 with row g):** code under test that carries a fingerprint of each real test
  file and forges only when the file on disk matches. The shadow file does not match, so it is run honestly and fails as
  it should. With every protected test visible to the worker this cannot be closed by any planted test. With held-out
  tests (P16) the worker has no fingerprint, a shadow run is indistinguishable from the real run, and shadowing every
  file makes the forgery certain to be caught; that is an argument for the split suite that P16 should weigh.
- A fingerprinting forgery is visible in the diff: product code that reads test files, hashes them or inspects the test
  framework. That is a reviewer's finding (G6) and could be a lint rule; neither is built here, and neither is a control.
- False `tampered` needs a test that passes against two different expected values. A test whose asserted value varies
  between runs can do that; such a test is already unreliable. M3 counts `tampered` and `inconsistent` on honest runs.
- Cost: one more process per shadowed file. M2.
- Tests whose assertions are all in helpers, loops or `subTest` blocks have no site. If a whole repository is like that
  it gets the fallback.

## Re-evaluate when

M3 shows any false `tampered`; M1 shows a forgery that recognises shadow runs without prior knowledge of the tests; P16
decides on held-out tests (then `shadow_files: all` for the held-out set).
