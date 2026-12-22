# 0171 P2: ten measurements, their units and what they cannot say

Date: 2026-12-22
Capability: measurement
Slug: `p2-what-is-measured-and-how`
Builds on: 0007, 0136 (reporting what was not measured)

## Status

Adopted for P2. Written before the code.

## Context

About 160 tries on 20 tasks give numbers that look exact and are not. Runs of one task resemble each other, and what is easy to count is
not always what was asked.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Intervals | Treat every try as independent | Three runs of a task are not |
| | **Resample tasks, keep each task's runs together** | Chosen; 10,000 resamples, a fixed seed, 90 % |
| Failed and cut tries | Report accepted work | The cost of a failure is part of the price |
| | **Publish every try** | Chosen |

## Decision

1. **Part A** measures one try: each task from the base its references make, three runs on T2, three on T3 for sixteen tasks (not docs
   or interface), in an order drawn by seed. No retry, no merge.
2. **Retries** are paired: up to eight rejected T2 tries, each continued once on T2 and once on T3, from the same patch and report.
3. **Part B** runs each spec once, from approval to its last merge, with two slots. Its cost is forecast from part A before it starts,
   and the forecast is stored before the first call.
4. **Dollars per accepted change** are all the dollars of a strategy over its accepted changes. For T2 then T3 it is computed from part A and the
   pairs, and compared with what part B paid.
5. **The replays** (M5) use the recorded price of each call in its order. A budget for a type comes from the other tasks only.
6. **Guesses get placeholders** until the register's owner numbers them: P2-G1 try budgets, P2-G2 the output assumed in a hold, P2-G3
   the pause factor, P2-G4 three tries.
7. **"Not measured"** is written wherever fewer than five tasks stand behind a number, or the thing did not happen. A
   hypothesis is held, not held or not measured.
8. Integration (question 1) and cost (question 2) are reported apart.

## Consequences

- With 20 tasks an acceptance rate has an interval of roughly 20 points either way. P2 can say "about half" and not "55 %".
- One author, one agent product and two repositories: nothing here is a claim about other languages or larger code bases.

## Re-evaluate when

- The pilot's spread differs so much from the guess that three runs cannot answer M3.
