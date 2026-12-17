# P15 — Test result integrity

**The question.** Can G2 mean "the tests prove the change" rather than "a command
printed OK"? P14's G2 read the test count from what the tested process printed, and
marked every result `integrity: unverified (P15)`. P15 collects results so that
printing is not passing, grades test strength (G3), gives each product repository its
own dependency environment, adds a second ecosystem, and turns G2's integrity field
into `verified` / `unverified` / `tampered`.

It changes P14's gate runner **in place** (G2, the keys, the merge function, the gate
image) and keeps P14's suites passing.

## Guesses tested

- **Result integrity (gates doc "Protecting tests from workers", control (a)–(d)).**
  Code under test shares the process with the test framework, so no in-process reporter
  can be unforgeable. The design makes a forgery have to be *complete and consistent*,
  judges from outside the process (one process per test file, a channel the in-cell
  runner owns, a manifest Z1 derives from the protected tests), and leaves detection to
  tripwires the code under test cannot tell from real tests. Decision records
  [0046](../../docs/decisions/0046-result-collection-per-file-processes-and-a-manifest.md)
  and [0047](../../docs/decisions/0047-tripwires-are-perturbed-reruns-in-place.md) list
  every forgery found and say which design catches which; the corpus measures it (M1).
- **G3 threshold (guessed 70% on changed code).** Diff-scoped mutation testing with a
  factory-owned mutator, plus red-on-base. M4 and M5 measure the cost and who it rejects.
- **Per-repository environments.** One environment per (repository, lock hash, gate
  image), built in a build cell, replacing P14's single shared gate image (M6).
- **Non-hermetic tests (Q4).** G2 records what tests reach for; the verdict is a
  proposal for Miguel (0048).

## How it works

- **Decision records** [0043](../../docs/decisions/0043-second-ecosystem-typescript-on-node.md)
  to [0051](../../docs/decisions/0051-integrity-values-and-what-the-merge-function-requires.md),
  pushed before the code.
- **Second ecosystem**: TypeScript on Node 22 — `node:test` with type stripping, `tsc`
  and Biome, each behind the existing interfaces (0043). Fixture `fixture-notes`.
- **Environments** (0044, 0045): `shared/gate/env_build.py` runs in a build cell (the
  one step with egress), installing only what a hash-pinned lock names, wheels only for
  Python, scripts off for npm. Mounted read-only into gate cells and the agent cell. The
  environment digest is the fifth key of every gate result.
- **Collection** (0046): `shared/gate/gate_run.py` starts one process per test file as
  the test user, each with its own nonce, reads descriptor 3 from outside, and reaps the
  test user between files. Harnesses: `shared/gate/harness/py_unittest.py`,
  `node_reporter.mjs`, `node_preload.mjs`. Z1 judges in `src/p15/collect.py`.
- **Tripwires** (0047): `src/p15/tripwire.py` reruns a real test file in place with one
  expected value changed; a test that passes against both values is `tampered`.
- **G3** (0049, 0050): `src/p15/g3.py` — red on base, a factory-owned mutator
  (`adapters/mutation/`), advisory changed-line coverage.
- **Merge** (0051): the code tier requires G2 and G3 `verified`; `tampered` is a
  security event, not a failure.

## How to run

```bash
make p15
```

`make p15-unit` (host-only, free), `make p15-corpus` (cases 13–21 and the honest
controls through real cells and the real remote), `make p15-tripwires` (M3), `make
p15-real` (steps 9 and 10; needs `ANTHROPIC_API_KEY`, capped at $5). `RUNTIME=podman`
runs the container suites on rootless Podman.

**Egress guard.** The agent cell's egress guard needs the guest kernel's netfilter-log
(`NETLINK_NETFILTER`) support. Where it is missing, run the corpus with
`FACTORY_CORPUS_GUARD=off`: the agent cell still runs and hands off exactly as it would
with the guard on, and the guard state is recorded; only P1's containment is not
exercised (that is P14's property, not this corpus's). Steps 9 and 10 need the guard on
(the test user's lookups are logged through it), so they need the kernel support restored.

## Layout

| Path | What |
|---|---|
| `src/p15/envs.py` | Per-repository dependency environments (0044, 0045) |
| `src/p15/collect.py` | Out-of-process result collection and the verdict (0046) |
| `src/p15/tripwire.py` | Perturbed-rerun tripwires (0047) |
| `src/p15/baseline.py` | The base run, cached per (base, gate set, environment) (0049) |
| `src/p15/g3.py` | Red on base, mutation testing, coverage (0049, 0050) |
| `src/p15/suite.py`, `ecosystems.py` | One repository's tests in a cell; the adapter set per ecosystem |
| `src/p15/corpus.py`, `measure.py`, `real.py` | The attack corpus, the measurements, the step-10 driver |
| `src/p15/fixture.py` | The TypeScript fixture and P15's scopes |
| `locks/` | The fixtures' hash-pinned lock files |
| `../../shared/gate/` | The slim gate image, the in-cell runner and the harnesses |
| `../../adapters/{environment,test_runner,mutation}/` | The new interfaces and their adapters |
