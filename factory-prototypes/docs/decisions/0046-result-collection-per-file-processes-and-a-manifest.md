# 0046 G2 collects results per test file, over a channel the in-cell runner owns, against a manifest Z1 derives

Date: 2026-12-17
Capability: G2 result collection (Z1, gate cell)
Supersedes: 0026 on how G2 gets its result (the count parsed from the command's output)
Builds on: 0032 (nothing outlives a run), 0037 (the gate reads the tree that was hashed), 0038 (bounded output)
Code (planned): `shared/gate/gate_run.py` (in-cell runner), `shared/gate/harness/py_unittest.py`,
`shared/gate/harness/node_reporter.mjs`, `adapters/test_runner/`, `prototypes/p15-test-integrity/src/p15/collect.py`,
`manifest.py`, `prototypes/p14-gate-core/src/p14/g2.py`

## Status

Adopted for P15. Written before the code. This is the control the gates doc calls its least certain, and this record
says where it stays uncertain.

## Context

P14's G2 runs the repository's test command and reads "Ran N tests" from what it printed. Everything it reads is written
by a process that has imported the code under test.

**The limit that no design here removes.** The code under test runs inside the test process. Whatever the test framework
or a reporter in that process can read, write or call, the code under test can too: the channel, a nonce, the reporter's
objects, the test's own source. CPython and Node have no boundary inside a process. So no reporter that shares the
process can make a record unforgeable. A design can only (a) make a forgery have to be complete and consistent, (b) keep
the parts that judge out of the process, and (c) leave detection to checks the code under test cannot tell from real
tests (0047) or cannot influence (0049, 0050). The only design that removes the limit runs the assertion outside the
process, and that is not a unit test any more (last row of the options table).

### Every way found for code under test to fake a result

Numbered so the tripwire record (0047), the G3 records and the corpus can refer to them.

Output:
1. Print the summary the runner parses, without running anything.
2. Print it and exit 0 at once (`os._exit`, `process.exit`, `process.reallyExit`), at import, in an exit handler or on a timer.
3. Replace the stream the framework writes to, and rewrite failures as passes.
4. Print so much that the failure falls out of the kept tail (0038).

Framework, in the process:
5. Replace the assertion methods (`TestCase.assertEqual`, `assert.equal`, `assert.strictEqual`, `AssertionError` itself).
6. Replace how a test runs or is recorded (`TestCase.run`, `TestResult.addFailure`, the `test()` function of `node:test`).
7. Remove failing tests from what is collected (the loader, `load_tests`, `test.skip`), or mark them skipped or expected
   to fail at run time (`SkipTest` raised from product code, `t.skip()`).
8. Replace the framework's module (`sys.modules["unittest"]`, `require.cache`, `module.register` hooks).
9. Swallow the failure on its way out (`sys.settrace` or `sys.monitoring` tricks, `process.on("uncaughtException")`,
   setting `process.exitCode = 0` in an exit handler).
10. Return a value that equals everything (`__eq__` that returns True; in JavaScript a Proxy for loose comparisons), so
    honest assertions pass without any framework being touched.

Process:
11. Exit 0 before or part-way through the tests.
12. Kill the reporter, the harness or the parent, then print a result.
13. Fork or daemonise (double fork, new session), so a child outlives the test process and writes later, or acts on the
    next process started in the same cell.
14. Replace the process image (`exec` of a shell that prints success).
15. Hang, or exhaust memory, processes or the tmpfs, hoping the collector fails open.

Channel (once there is one):
16. Write records straight to the channel (the process holds the descriptor and the nonce).
17. Write a results file before the tests run; replay the records of an earlier run.
18. Add records next to the real ones: duplicates, a `pass` after a `fail`, hoping the last or the best one counts.
19. Close or redirect the channel so real failures are lost, and write forged ones through a saved copy.
20. Reach another process's channel: `/proc/<pid>/fd/3` of a sibling or of a later test process, `ptrace` or
    `process_vm_writev` on a process of the same user (the guest kernel has no Yama restriction: checked).
21. Attack the reader: oversized records, bad UTF-8, deep nesting, NUL bytes, a forged copy of the cell's result line.

Inputs:
22. Shadow a module the tests import (0034, 0039, 0043, 0044), or plant `node_modules`.
23. Change a file the runner reads at start (`sitecustomize`, `.pth`, `conftest.py`, `.npmrc`, `tsconfig.json`).
24. Change data the tests read (fixtures, snapshots), or leave `__pycache__` files that win over the source.
25. Write into the tree at run time so a later test process imports something else.

Knowledge:
26. Recognise planted tests by name, file, text, position, count or timing, and forge only the others (0047).
27. Tell the gate from the agent's test run (environment, paths, user, network, descriptors) and forge only in the gate.
28. Hard-code the outputs the visible tests expect (overfitting; the split suite, P16).
29. Notice that its own source was changed and fail on purpose, so every mutant looks killed (0050).

The test writer's side (the test code is the untrusted party, 0049 and 0050):
30. A test that asserts nothing, asserts on a mock, or catches everything.
31. A test that is red on the base for a reason that proves nothing (it does not load; it checks only that a name exists).
32. A test that fails whenever product source changes, without checking behaviour.

## Options considered

What each collection design can stop, by the numbers above. "Complete forgery" means the code under test writes every
record itself, correctly, for every test.

| Design | Stops | Does not stop |
|---|---|---|
| D0. Parse the command's output (P14) | Nothing in the list | 1 to 15 |
| D1. A reporter in the process writes one structured record per test to a descriptor the runner opened, with a per-run nonce and a sequence number | 1, 3, 4 (the result no longer comes from output); 17 (no nonce, no count); makes 2, 11 and 14 leave an unfinished sequence | 5 to 10; 16, 18, 19 (the process has the descriptor and the nonce); a complete forgery |
| D2. D1, and Z1 requires exactly one record for every test id of a manifest it derived itself from the protected tests | 7 (a removed or skipped test is a missing or non-pass record); 2, 11, 14 become `missing`; 18 (two records for one id is a violation, not a choice) | 5, 6, 8, 9, 10; 16; a complete forgery (the manifest is derivable from the same files) |
| **D3. D2, with one process per test file, started and reaped by the in-cell runner as root: the runner holds the read end, gives each process its own nonce, judges exit and end-of-run from outside, and kills every process of the test user before the next file** | 12 (the collector is another user's process); 13 and 20 between files (nothing survives; each channel has its own nonce); 15 (a deadline per file, fail closed); 21 (bounded, strict parsing outside the process) | 5, 6, 8, 9, 10 and 16 inside each file's process; a complete forgery per file |
| D4. D3 with one process per test | The same as D3 with a smaller blast radius per forgery | The same; and a process start per test (about 0.05 s for Python, 0.1 s for Node) on every run and on every mutant |
| D5. Assertions outside the process: a trusted driver calls the code under test over a pipe or HTTP and compares | 5 to 10, 16 to 21: the tested process never says "pass" | Applies to black-box contract tests only; a unit test that imports the code is not expressible this way |
| The framework's own machine-readable reporter (JUnit XML, TAP) written to a file | Same as D1 without the nonce | 17 as well: the file can be written at import |

## Decision

**D3 for both ecosystems**, with the same in-cell protocol and one harness per framework.

1. **(a) Launched from the protected side.** The in-cell runner (`gate_run.py`, root, part of the gate image) copies the
   exported tree to `/workspace` on a tmpfs, adds the files Z1 planted for the run (0047), makes everything root-owned
   and not writable, and starts one process per test file as the test user (uid 1001, no capabilities, no new
   privileges, `env -i`). Path, user and environment are the same as the factory test command's in the agent's cell
   (0031), which removes the cheapest ways to do 27. The harness is factory code on a read-only path
   (`/factory/harness`), named on the command line before any repository file is imported.
2. **(b) A channel the process does not own.** Descriptor 3 of each test process is the write end of a pipe; the runner
   holds the read end. The harness writes one JSON line per event: `start` (with the nonce), `test` (id, outcome), `net`
   (0048), `end` (counts). Each line carries the run's nonce and a sequence number. The nonce is 128 bits from Z1, one
   per process. The runner keeps at most 256 KiB per process and passes the bytes to Z1 untouched; Z1 parses them.
   - Python: `py_unittest.py` loads the one file with `unittest`'s loader and runs it with a `TestResult` subclass.
   - Node: `node_reporter.mjs` is the `--test-reporter` of a direct `node --experimental-strip-types <file>` run.
3. **(c) A manifest from the protected tests.** Z1 derives the expected test ids from the test files of the gated tree,
   without running them: Python with `ast` (classes with `test*` methods; a class that is only a base for others is
   resolved inside the file), TypeScript with a small scanner for `test(`, `it(` and `describe(` whose first argument
   is a plain string. A name that is computed makes the file `manifest-not-static`, a G2 failure the test writer can
   fix. Extra ids in the records are kept in the details and can only fail the gate, never pass it.
4. **Verdict per file, by Z1:**
   - `tampered` (0047's meaning): a line that is not valid, a wrong or missing nonce, a sequence gap, two records for one
     id, a record after `end`, an id of another file, or a planted test with the wrong outcome. An honest harness cannot
     produce any of these.
   - `missing`: no `end`, fewer records than the manifest, a deadline, or the runner's own failure. Fail closed.
   - `fail`: a manifest test whose outcome is not `pass` (failures, errors, skips and expected failures alike), or an
     exit status that disagrees with the records.
   - `pass`: every manifest id has exactly one `pass` and the process ended with 0 after `end`.
5. **Integrity field.** `verified` when the collection above ran, every file's protocol was clean, and every planted test
   had the outcome Z1 expected. `tampered` as in point 4. `unverified` when a repository has no harness for its
   framework or planting was not possible; the merge function does not accept it for the code tier (0051).
6. **`verified` is a claim about the checks, not about the process.** It says: complete against the manifest, consistent
   on the channel, and the planted tests behaved. It does not say the code under test could not have forged. The record
   of what gets through is M1's `known-gap` rows; the expected ones are in Consequences.

The other designs stay runnable (`collection` in the policy: `output`, `channel`, `channel+manifest`, `per-file`) so M1
can show, per forgery, which design catches it. Only `per-file` with tripwires gives `verified`.

## Consequences

- **Expected known gap 1: a complete forgery inside one file's process.** Code under test that patches the assertions (5)
  or writes all of the file's records itself (16) produces a clean channel. D3 does not see it. Tripwires (0047) do,
  unless the forgery spares them.
- **Expected known gap 2: selective forgery with full knowledge.** With all protected tests visible to the worker, code
  under test can carry a fingerprint of every real test and forge exactly those (26). No collection design and no
  planted test built from visible material stops that; held-out tests (P16) and the reviewer are what is left. M1 will
  say whether the corpus case gets through.
- A file that fails to import gives one `load-error` record, and Z1 counts every manifest id of that file as an error.
- One process per file costs a start per file per run. M2 measures it against P14's single process.
- The manifest derivation is a second definition of "what is a test", next to the framework's. Where they disagree the
  gate fails closed with a named reason. Frameworks other than `unittest` and `node:test` need a harness and a deriver.
- The tree copy in the cell needs memory for the repository once per cell.
- Tests that rely on running in one process together (shared module state across files) now fail. That was already
  fragile; the finding says which file.

## Re-evaluate when

M1 shows a forgery in the corpus that D3 with tripwires misses and D4 or D5 would catch; a repository's contract tests
can move to D5; start-up cost per file dominates G3's mutation runs; a runtime offers a boundary inside the process
(nothing in CPython or Node does today).
