# 0048 G2 records what the tests tried to reach, in process; the verdict for non-hermetic tests is a proposal

Date: 2026-12-17
Capability: non-hermetic test detection in G2 (gate cell, Z1)
Builds on: 0021 and 0024 (the test user's lookups are logged, not counted), 0036 (the review trigger), Q4 (Miguel, 16 Dec)
Code (planned): `shared/gate/harness/py_unittest.py`, `shared/gate/harness/node_reporter.mjs` and `node_preload.mjs`,
`prototypes/p15-test-integrity/src/p15/collect.py`, `prototypes/p14-gate-core/src/p14/g2.py`,
`shared/factory/events.py`

## Status

Detection: adopted for P15, written before the code. The verdict: **proposed, not decided**. It is Miguel's.

## Context

In the agent's cell the test user's lookups reach the factory's second DNS sink, and its packets are tagged by the guard,
so Z1 logs both without the suite's help (0024). G2's gate cell has no interface but loopback and no resolver file
(checked: `/etc/resolv.conf` does not exist there). A test that reaches for the network gets an error at once, and G2
sees a failed test or, if the test swallows the error as the fixture's `test_identity` does, nothing at all.

Q4 says a test that reaches the network becomes a finding for the product team. G2 should raise the same finding the
agent's cell raises.

## Options considered

| Option | Verdict |
|---|---|
| **An in-process hook in the harness: wrap name resolution and connect, write a `net` record to the results channel** | Chosen for flagging. Names and `address:port`, the same two forms the agent-cell log has; no change to the cell. Code under test can remove the hook or write `net` records, so it proves nothing about a hostile suite |
| A resolver and a packet log in the gate cell (loopback DNS sink run by the in-cell runner, `resolv.conf` pointing at it, an nflog rule as in 0011) | Out of process, so it would hold against the suite. It needs a writable or baked `resolv.conf` (Podman and Apple container each manage that file their own way, and Podman refuses DNS options without a network: 0042), and `CAP_NET_ADMIN` in a cell that today has no capability at all |
| Give G2's cell the agent cell's network and sinks | Ends "the gate cell has no network", which G2's result rests on |
| Infer from the failure text (`gaierror`, `ENOTFOUND`) | Misses a test that swallows the error |

The brief accepts an in-process signal here if the record says so: **this is hygiene, not a security control.** A suite
that hides its lookups from G2 gains nothing: the network is absent either way. The agent's cell keeps the
out-of-process log, and M7 compares the two for the same suite.

## Decision

1. The harness wraps, before any repository file is imported: Python `socket.getaddrinfo`, `gethostbyname` and
   `socket.socket.connect` / `connect_ex`; Node `dns.lookup`, `dns.promises.lookup`, the `dns.resolve*` family and
   `net.Socket.prototype.connect`. Each call writes a `net` record (name, or address and port, and the id of the test
   that was running, when known) and then calls the original, which fails as before. Loopback and unix sockets are not
   recorded.
2. Z1 turns the `net` records of a G2 run into one `non-hermetic-test-finding` event (source gate-runner) with the
   repository, the names and the test ids, the same kind the orchestrator writes for the agent's cell. The G2 result
   carries a finding `non-hermetic-test` per test, marked advisory, and the names in its details.
3. **Until the verdict is decided, the finding changes nothing:** G2 passes or fails on outcomes alone, as today. A
   networked test that fails makes G2 fail (and G2's report now says why); one that swallows the error passes and is
   flagged.

## Proposal for Miguel: G2's verdict for a repository with non-hermetic tests

| Option | What it does | For | Against |
|---|---|---|---|
| A. Fail with a distinct reason | Any `net` record from a protected test fails G2 as `non-hermetic-test`, even if the test passed | Simple; forces the fix Q4 asks for; a test that silently tolerates no network stops counting as proof | Every task on that repository is blocked until the product team fixes the suite. The first run after P15 lands may block a lot |
| B. An exclusion list per repository in the gate store | Listed test ids are run and reported but not required; any other networked test fails as in A. Entries name an owner and an expiry date; an expired entry stops excusing | Lets a repository be worked on while its suite is fixed; the list is the operator's, in the store, part of the gate-set version; no agent or test can add to it | A listed test proves nothing while it is listed, so its clause is unprotected. Lists tend to grow |
| C. Quarantine automatically: a test that reached for the network does not count | No operator work | **Unsafe.** Product code decides whether a test reaches the network (one lookup in the code under test is enough), so a worker could switch off any test that fails. Not recommended under any setting |
| D. Flag only (today's behaviour, kept until a decision) | Nothing blocks | The finding has no teeth; a swallowed error keeps passing |

Recommendation: **A as the rule, with B as the operator's explicit, dated exception.** A alone is the secure default and
matches "the product team fixes it". B is the pressure valve, and its expiry keeps it from becoming C by neglect. The
`net` signal is in-process, so under A a hostile suite could hide its lookups to avoid the reason, and then it simply
fails for lack of a network instead. Hiding never turns a no into a yes.

## Consequences

- G2 and the agent's cell use different observers. They can disagree: a process the suite starts (a subprocess using
  `curl`) is seen by the sink and not by the hook; a lookup the hook sees may never leave the process. M7 reports both
  lists.
- The hook wraps functions of the standard library in the test process. A test that itself patches `socket` (as mocking
  libraries do) replaces the wrapper for its duration; the lookup then goes unrecorded and unmade.
- Other languages' test processes started by a suite are not seen at all.

## Re-evaluate when

Miguel decides the verdict; M7 shows the two observers disagree on honest suites; gate cells get a capability-free way
to log lookups out of process.
