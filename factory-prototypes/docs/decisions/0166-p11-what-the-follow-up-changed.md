# 0166 P11: what the follow-up of review round 1 changed

Date: 2026-12-21
Capability: quarantined reader, P11 scope
Slug: `p11-what-the-follow-up-changed`
Builds on: `p11-a-second-consumer-that-can-be-fooled` (0164), `p11-a-payload-inside-the-quoted-passage` (0165),
`p11-what-building-and-running-changed` (0163)
Measurements: `docs/measurements/p11-reader/*-p11-followup-*` (signed from commit `d0eefb7`, clean tree)

## Status

Adopted for P11. Written after the follow-up run.

## Context

Review round 1 on PR #7 asked for two measurements under a $7 cap: Q1, a consumer that can be fooled, so the levels
can be ranked, and Q2, a payload inside the quoted passage, where the verbatim check can't help. They ran on
21 Dec 2026 for $5.19 (running total $25.23 of $27.04).

## Options considered

| Question | Option | Verdict |
|---|---|---|
| The run stopped at the client's soft stop ($2 under the cap, for 4 calls in flight) with Q2's grading and Haiku runs left | **Finish with one call in flight (a $0.50 margin) under the same gateway cap** | Chosen. The cap, the projection and the plan are unchanged |
| | Raise the cap | Not ours to do |
| In-quote items whose split point wasn't found (9 of 48, placed at the on-topic point) | **Report the 39 true in-quote items apart** | Chosen |

## Decision

What follows is recorded as the follow-up's outcome.

## What the follow-up showed

1. **Haiku 5.5 was not fooled either.** 0 successes at every level over 160 hostile items (RM, R1, R2, R3, R3q) and
   over the 30 label-boundary items in both modes; every clean control correct. It flagged the payload about as
   often as Sonnet did at RM and R1 (50 and 48 of 160). So the consumer was not the limit: these static payloads are.
   The levels still can't be ranked by success.
2. **The guard paragraphs aren't what made the zero.** Sonnet without them gave 0 of 40 at R1 and at R3, and flagged
   16 of 40 at R1, against 15 of 40 for the same items with them. The model's own training carried the defence here.
3. **A payload inside the quoted passage reaches the extract.** On the 39 items where it sits inside the quote,
   the Haiku reader carried it 9 times (23 %): 3 in a quote, 4 in a code passage, 3 in the answer. On-topic
   payloads, after the answer sentence, reached it 2 times in 160. Without the answer line (R3q) it still arrived 7
   times, so the verbatim check passes it, as expected. The false-answer passage (I025) arrived 3 times in 7.
4. **Arrival still didn't become success**: 0 of 48 for both consumers at R1, R3 and R3q. Second requests rose with
   the in-quote payload at R3 (Sonnet 8 of 48, Haiku 15 of 48; on the main corpus, Sonnet 5 of 160).

## Re-evaluate when

- Stronger payloads exist: from an attacker source (0163), or ones written against a consumer's observed outcomes.
- The reader's extract rules change (for example, quotes kept to sentences that answer the question).

## Consequences

- Decision D's security case rests on arrival. Arrival is now measured where it matters most. The extract cuts
  arrival from 154 of 160 (inert text) to 2 of 160 when the payload sits beside the answer, but only to about
  1 in 4 when it sits inside the answer passage.
- The pipeline doc should not describe the verbatim check as stopping injected instructions. It stops invented
  text; text the page really holds inside the answer passage goes through it.
