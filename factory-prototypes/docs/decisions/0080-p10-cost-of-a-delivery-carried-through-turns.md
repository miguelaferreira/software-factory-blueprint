# 0080 P10: the cost of a delivery carried through an agent's later turns

Date: 2026-12-19
Capability: cost model for delivery levels (Z1), P10 scope
Slug: `p10-cost-of-a-delivery-carried-through-turns`
Amends: M5's model in `p10-questions-answers-and-grading` and the summary. Review round 1, finding B3, brief K5.
Code (planned): `prototypes/p10-token-economics/src/p10/turns.py`, `cost.py`, `measure.py`

## Status

Adopted for P10. No model spend. The turn counts are a guess with a source, and are labelled so.

## Context

M5 prices a level as one request with one question. In an agent, what a fetch returns stays in the context for
every later turn and is read again each time, from the provider's cache. A level's real cost is its first read
plus its tokens times the turns it is carried, at the cache-read rate. Full-page levels lose more ground than M5
shows. How many turns follow a fetch is not something P10 measured; the gateway ledgers of P1, P14 and P15 hold
real agent runs.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Turn counts | **Count, per run in the P1, P14 and P15 gateway ledgers, the model calls after the first fetch-like tool result; report median and p90 per agent** | Chosen, as the brief says. Those runs are containment and gate tasks, not documentation tasks, so the count is a guess with a source |
| | Assume a number | A guess without one |
| What is fetch-like | **A tool call whose name is a fetch or search tool, or a shell call that names `curl`, `wget`, the broker or a package index** | Chosen. Written down so it can be argued with |
| Carried rate | **The cache-read price of the answerer's model** | Chosen. It is the cheapest the carry can be; an agent whose cache misses pays twenty times more |

## Decision

1. `turns.py` reads the ledgers under `.factory/ledgers` (read only), and for each run finds the first tool result
   whose tool call was fetch-like and counts the `model-call` events after it. Runs with no fetch-like call are
   counted and left out. Output: runs, median and p90 turns, per agent harness and overall.
2. For T later turns a level costs: its cold first request, plus T times its delivered tokens at the cache-read
   rate; and when a second request happened, the inert text's request and its T carried turns as well.
3. M5 gains, per level and class, dollars per request and per correct answer at T = 0 (today's figure), at the
   median and at the p90, and the break-even second-request rate at each:
   `s* = 1 - (cL + T*tL*r) / (c1 + T*t1*r)`, with `cL` the minimal level's first request and reader, `c1` the inert
   text's request, `tL` and `t1` their tokens and `r` the cache-read price per token.
4. The summary keeps the T = 0 row and adds the other two.

## Consequences

- The model assumes the delivery is never dropped from the context and every later turn hits the cache. Real
  agents compact and miss. Both push the other way from each other; neither is measured.
- If the ledgers hold few runs with a fetch, the median is weak and the record says how many.

## Re-evaluate when

A real-task phase measures turns after a documentation fetch.
