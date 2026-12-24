# 0161 P2: two repositories, frozen by hash

Date: 2026-12-22
Capability: first end-to-end run, tasks
Slug: `p2-two-frozen-repositories`
Builds on: 0013 (agent configuration), 0044 (environments), 0046 (static manifest)

## Status

Adopted for P2. Written before the change, after the unchanged gates had been tried on the repository (22 Dec 2026).

## Context

The larger repository is the source release of `Markdown` 3.11.4, the small one `fixture-notes` (P15). The release is an
untrusted download. The unchanged gates were tried on it before anything was changed. One honest change of a docstring:

| Gate | Result on Markdown as released | Cause |
|---|---|---|
| G1 | 428 findings, for a change that adds none | It judges the whole tree (0162) |
| G2 | The base cannot be verified | One test file has a `load_tests` hook, which a static manifest refuses |
| G2, hook removed | 373 of 950 tests in error on the base, and the base counts as verified | The package finds its extensions by entry points, which are in the release's `egg-info`; one test file needs PyYAML |
| G2, both supplied | Every change rejected | A test generated at run time skips, and an unlisted test that skips counts as failed |
| G3 | 0 of 15 mutants killed, for a tested feature | A defect in how a mutant's runs stop (0164) |

## Options considered

| Question | Option | Verdict |
|---|---|---|
| `load_tests` and the skipping generated test | Teach G2 dynamic tests | A new gate rule for one repository; dynamic tests are what 0046 refuses on purpose |
| | **Take both out of the frozen copy** | Chosen. The hook only stops one class from running twice, the skipped test never runs |
| Entry points | Install the package in the environment | The environment would hold the code under change |
| | **Keep `Markdown.egg-info/` in the tree** | Chosen: it is what an editable install leaves in a checkout |
| PyYAML | Leave `test_apis.py` in error | 90 tests of the public API would judge nothing |
| | **Pin it, with the lock `fixture-blog` already has** | Chosen: no new package enters the factory |

## Decision

1. **The source.** The archive is pinned by SHA-256 and read, never run, on the host. Only regular files are taken. Agent
   configuration (0013's list) and what a checkout would not hold are left out. It is fetched once from PyPI into
   `.factory/p2/sources/`; nothing of it is committed.
2. **The preparation**, in code: `load_tests` removed from one test file; the always-skipped `codehilite` fixture removed
   with its exclusion; a lock file added; then the planted faults, which are committed as patches.
3. **The pin.** One hash over the prepared tree. A run whose tree has another hash refuses to start.
4. **Faults.** Two are planted, one inside a function and one across two modules. The suite stays green with both, since a
   fault the tests already catch would need no test-writer. If an existing test catches one, that test is removed with
   the fault, and the README says which.
5. **Not used:** `inlinepatterns.py`, whose 56,024 bytes are over G0's 30,000-byte limit for a file. No task edits a file over it.

## Consequences

- 950 tests are listed, 945 pass and 5 skip; the generated ones run as well and G2 judges them.
- The base takes 15 s in a gate cell and 21 s with coverage, against 2.5 s for the suite in one process: each file has a
  process and a world of its own.
- **Findings for the gates design:** a repository with one dynamic test file, one generated test that skips or one source
  file over 30,000 bytes cannot be taken on as it is, and a base with a tenth of its tests in error still counts as verified.
- A model may remember Markdown's code, and so the lines a fault replaced. The report says so beside every number for a fix.

## Re-evaluate when

- The factory takes on a real existing repository: these preparation steps become a list for that work, not for P2.
