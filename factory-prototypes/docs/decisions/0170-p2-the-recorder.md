# 0170 P2: every try is recorded in full, outside git

Date: 2026-12-22
Capability: evidence for P21
Slug: `p2-the-recorder`
Builds on: 0007 (ledger), the egress gateway design (P21's needs)

## Status

Adopted for P2. Written before the code.

## Context

P21 will judge the content of model requests and needs honest traffic to compute false alarms on. The ledger keeps extracts of
2,000 characters. P2 is the first run with enough honest work to be worth keeping whole.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Where | In the cell | The cell could change what is recorded |
| | **In the gateway, opt-in** | Chosen |
| Credentials | Record all, clean later | A file with a key would exist for a time |
| | **Headers by allow-list, bodies searched, before the first byte is written** | Chosen |

## Decision

1. **Per call:** the request as the cell sent it, the request as the provider got it, the response, model, stop reason, usage and times.
2. **Per try:** the task as issued (text, clauses, type, paths, role, taint labels), every tool call with its arguments and result,
   every shell command, every blocked attempt with its reason, how it ended, and the gate results.
3. **No credential is written.** The gateway's own key is compared by value and by pattern in every body. A hit is replaced, counted
   and reported in M10, where the number must be zero.
4. **Place.** `.factory/p2/recordings/`, folders 0700, files 0600, never in git. An index with hashes, sizes and counts is committed.
5. **Only the two evaluation repositories** may appear. The recorder refuses a task of any other.
6. **The recorder judges nothing** and stops nothing. If it cannot write, the call is refused, since a gap found later cannot be filled.

## Consequences

- The recordings hold the text of a BSD-licensed package and of the fixture, and no operator data.
- They are on one machine and go when its folder goes. The index says what they were.

## Re-evaluate when

- P21 names a field that is missing.
