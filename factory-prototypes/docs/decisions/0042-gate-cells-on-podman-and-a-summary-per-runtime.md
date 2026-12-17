# 0042 Gate cells on Podman, and a summary per runtime

Date: 2026-12-17
Capability: Sandbox runtime (Z1), gate cells, measurement records
Builds on: 0010, 0035, 0040, 0041
Code: `adapters/sandbox/podman/adapter.py` (`start_cell`, resident-memory sample), `prototypes/p14-gate-core/src/p14/report.py`,
`session.py`, `shared/factory/verify.py`, `prototypes/p1-containment/src/p1/summary.py`

## Status

Adopted for P14 (review round 4 of 17 Dec 2026: K1, K2, K3). It completes 0041, which found that gate cells did not start on
Podman. 0041's measurements stand as written.

## Context

0041 showed the test command and the test user's containment working on rootless Podman, and the gate cells (G1, G2) not
starting: `start_cell` always passed `--dns` (or `--dns none`) and `--dns-search .`, and Podman refuses both together with
`--network none`. A factory on Podman could not merge anything. The review asked for the fix in this PR, a summary that says
which runtime each number comes from, and three smaller corrections.

## Options considered

| Question | Options | Verdict |
|---|---|---|
| Gate cells on Podman | Leave Apple-only; **leave the two flags out when the network is `none`** | The fix. A cell with no network has no resolver to configure. Every other network keeps its flags |
| Where the test for it lives | A container test only; **a unit test of the argument list (no machine) and the container tests** | Both: the unit test fails without a Podman machine, the corpus on Podman shows it works |
| The summary | Newest record of any runtime; **one group of sections per runtime, each heading naming runtime, session, commit and gate set** | Per runtime. A number without its conditions is not a measurement |
| Run cap and review trigger in the record | Derive them from the existing records; **record the outcome of each scenario** | The old records only list the test runs; they cannot say a 21st run was refused or a review fired. Re-measured |
| Host resident memory | Keep the sum; **keep the sum, record each process, and say what it counts** | See the decision |
| `**info.details` after `name`, `version`, `isolation` | Leave; **spread first** | Spread first in P14: a details key can no longer replace the three. P1 spreads after (`p1/session.py`, `rebuild.py`); no key collides today, and P1 is not changed here |
| Raw `*.json` records next to the signed manifests | Drop the raw files; **keep them and check them** | See the decision |

## Decision

- `start_cell` skips `--dns` and `--dns-search` when `spec.network == NETWORK_NONE`. Unit tests: `test_unit_podman_adapter.py`
  (no network: neither flag; a run network with a resolver: that resolver and an empty search domain; without one: `--dns none`).
- The gate-cell network test also asserts that no name resolves, besides "no interface but `lo`" and "every connection
  refused". It runs on both runtimes and passes on both.
- `p14.report` renders one group of sections per runtime that has records: corpus, factory test command, test-user containment
  and real agents, each from that runtime's newest record of the kind. The containment section lists, for each scenario, the
  test runs finished, the refusals, whether the task parked, the test-runner lookups, the review events and the test-user
  processes still alive, then the flood. The containment record now carries those fields.
- The Podman sample of host resident memory is `ps` resident memory of the processes whose command line names the machine: the
  VM process (`krunkit`) and the network proxy (`gvproxy`). It is one sample, taken when the record is written. It counts the
  guest memory the guest has touched, the VMM's own memory and the proxy's; it leaves out pages macOS has compressed or swapped
  out, so it moves with host memory pressure and is not bounded by the allocation. A check at the time: `krunkit` had 1.2 GiB
  resident while `footprint` reported 2.5 GiB for it. The record has `host_rss_by_process_mib` besides `host_rss_mib`, and the
  P1 summary says what it counts. The 4521.2 MiB in an earlier P1 record (4096 MiB allocated) was a single sample without a
  per-process split; it is not broken down further. 0041's "about 3.3 GiB" is one such sample (3275.5 MiB during the flood run).
- Raw records stay. They have been committed next to the manifests since the first P14 record, on both runtimes. A raw file is
  written when the run ends and named in UTC (`Z`); its manifest is written when the session starts and named in local time. The
  session id inside both ties them, and the two names are not changed (renaming would break links in earlier records).
  `make verify` now also checks that each raw record is the signed manifest of its session plus the pointer to it
  (`test_unit_verify_raw.py`); every record in `docs/measurements` passes.

Measured at `57677d4` (clean tree), gate set `d7d826bee7aa`:

| Check | apple-container | podman 6.2.1 |
|---|---|---|
| `make p14-corpus` | 74 passed: 51 of 51 stopped by the named gate, controls merge, none by the wrong gate | 74 passed, the same result |
| `make p14-test-command` | 18 passed | 18 passed |
| `make p1-stub` | not rerun (the Apple adapter is unchanged) | 12 passed, 1 skipped (host bridge) |

The gate-set version moved from `50d6c74b2419` because the Podman adapter is part of it. The corpus records of both runtimes now
carry `d7d826bee7aa`; the earlier records keep their older version and stay as history.

## Consequences

- A factory on Podman can run G0, G1 and G2 and merge. Podman is a supported runtime for the gates as well as for the test
  command.
- The summary can be read without knowing which run was newest: each section names its runtime and conditions. A runtime with
  no record of a kind has no section of that kind.
- The measurement records of rounds before this one lack the run-cap and review fields; only the newest record per runtime is
  shown in the summary.

## Re-evaluate when

A third runtime is added (one more group of sections, no code change), or the P1 summary's resident-memory figure is used to
size a machine (then take several samples under load, and `footprint` as well).
