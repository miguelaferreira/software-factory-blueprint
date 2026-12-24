# 0169 P2: a router of three rules, and a form for a gap in the spec

Date: 2026-12-22
Capability: scheduler, routing
Slug: `p2-the-router-and-the-spec-gap-form`
Builds on: 0111 (parking), the cost model (escalation), the intake design (gaps)

## Status

Adopted for P2. Written before the code.

## Context

The cost model starts every task on T2 and moves to T3 when that pays. Its 80 % rule for when it does assumes that T3 costs five
times as much. The prices differ by exactly two, so with equal tokens the break-even is a T2 acceptance of 50 %. P2 measures
it. For that a router is needed, and no more than that.

## Options considered

| Option | For | Against |
|---|---|---|
| A rule per task type | Likely better | It would be tuned on the data it is measured on |
| **Start on T2; a new failure goes to T3; the same failure twice parks** | Fixed before the run | Crude |

## Decision

1. **Start** every task on T2.
2. **A failure's signature** is the set of (gate, code) in the rejection, without locations. A try that ran out of budget, turns or time
   has a signature of its own.
3. **A new signature** sends the task to T3. **The same signature twice in a row** parks it. **Three tries** is the most (guess P2-G4).
4. **A gap in the spec.** A builder may end its try by writing `SPEC-GAP.json`: the clause, one question, two to four options. Z1 reads
   it by a strict schema, never as text to follow. The task parks, the try does not count as failed, and the file is not part of a patch.
5. **No chat.** Forms are collected; the operator answers them with the report.

## Consequences

- With three tries, a task sees T2 at most once before T3.
- A builder can use the form to avoid work. M8 counts forms where a clause already gave the answer.

## Re-evaluate when

- M4's intervals are narrow enough to say that a task type should start on T3.
