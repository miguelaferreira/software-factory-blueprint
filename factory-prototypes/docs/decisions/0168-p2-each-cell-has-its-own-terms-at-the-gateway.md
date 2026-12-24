# 0168 P2: each cell has its own policy, model and budget at the gateway

Date: 2026-12-22
Capability: model gateway
Slug: `p2-each-cell-has-its-own-terms-at-the-gateway`
Builds on: 0006 (gateway), 0132 (sessions and caps)

## Status

Adopted for P2. Written before the code.

## Context

The gateway has one policy, replaced at the start of each run, and one budget for the session. With two cells at once, the
second cell's policy would judge the first cell's calls, and neither would have a cap of its own.

## Options considered

| Option | For | Against |
|---|---|---|
| A gateway per cell | Nothing shared | The firewall admits one port |
| **Terms bound to the cell, found by its address as its run already is** | The lookup exists | None found on Apple container |

## Decision

1. **Terms** are a policy, the models the cell may call, and a budget. They are bound when the cell's address is, and end with it.
   A cell without terms gets the session's, as today, so earlier prototypes are unchanged.
2. **A model that is not in the terms is refused.** The agent's small background model (Haiku 5.5) is listed beside the task's own, since
   the pinned agent calls it; its spend counts for the try and is reported apart.
3. **Holds.** Before a call its price is estimated and held; when it ends the hold becomes the real price. For a try, the
   estimate is the request's bytes over 3 as tokens at the cache-write price, plus 4,000 tokens of output (guess
   P2-G2). For the session's cap it is the request's full `max_tokens`, so the cap holds in the worst case.
4. **At 80 %** of a try's budget, a warning goes into the ledger, once. **At 100 %** the call is refused and Z1 ends the cell. The
   hand-off note is Z1's: what was spent, how many calls, which files changed.
5. **First budgets:** $1.50 a try on T2 and $3 on T3 (guess P2-G1), wide on purpose, so M5 can replay lower ones.
   A task has the sum of its tries.

## Consequences

- A try can pass its budget by the difference between 4,000 tokens and what its last call really wrote. M5 reports by how much.
- Behind a Podman relay every cell has the relay's address, so there one cell runs at a time.

## Re-evaluate when

- M5 shows a budget that would have cut honest work, or runaways that were not cut.
