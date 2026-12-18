# 0076 P10: what the token counts changed before the pilot

Date: 2026-12-18
Capability: evaluation harness and its budget (Z1), P10 scope
Slug: `p10-what-the-token-counts-changed`
Amends: `p10-metered-calls-from-a-host-process` (point 7), `p10-questions-answers-and-grading` (point 3),
`p10-reader-schema-and-verbatim-check` (point 7), `p10-what-building-changed` (point 2)
Code: `prototypes/p10-token-economics/src/p10/project.py`, `metered.py`, `answers.py`, `reader.py`

## Status

Adopted for P10. Written after every page level was counted (records at `ba99293`) and before the first model call.

## Context

The brief guessed a raw page at about 40,000 tokens and inert text at about 8,000. Counted on the 229 pages: the
median raw page is 108,597 tokens and 95 pages are over 150,000; stdlib inert text is 10,843 at the median with a
long tail (p90 61,480); the Markdown baseline is 16,737. Priced from these counts, with a guess of 900 output
tokens a call, the plan as recorded costs about $46, and the 10-page pilot about $4.40 against its $3 cap. Three
things follow before any money is spent:

- A projection that multiplies ten pages' average cost by ten is wrong when sizes are this skewed.
- The pilot will not finish ten pages under $3, so what it measures has to survive stopping early.
- Deliveries over 150,000 tokens exist at levels other than raw, and the per-call ceiling of $0.50 would have
  refused them with a different outcome code than a raw page that "does not fit".

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Projection | **Price every planned page from its counted tokens; take from the pilot only per-call rates and a correction factor per step** | Chosen. Token counts exist for the whole corpus and are free |
| | Pilot average per page times the number of pages (the first record) | Wrong by the tail: one 60,000-token page costs as much as six median ones |
| Pilot under $3 | **Smallest pages first, two calls in flight, stop $1 under the cap; rates come from the pages that finished** | Chosen. The pilot's pages are part of the full run, so their order biases nothing but the pilot's own coverage |
| | Raise the pilot's cap | Not mine to raise |
| | Fewer pilot pages | Fewer calls to take rates from |
| Over 150,000 tokens | **"Does not fit" at every level, not only raw** | Chosen. One rule, one outcome code |
| Reader's cache mark | **Only for the cheap reader, which reads three questions a page; not for the mid reader, which reads one** | Chosen. A cache write costs a quarter more and is never read back |

## Decision

1. **Projection.** For each of the 100 question pages: the dump, Markdown, inert and (for the raw subsample) raw
   token counts give the input of every call; the pilot gives mean output tokens and prompt overhead per step, the
   mean number of questions kept, the ask-for-more rate per minimal level, the mean size of a section delivery and
   an extract, and the judge's cost per answer. Each step's total is then multiplied by that step's ratio of
   actual to modelled cost on the pilot pages that finished. A step the pilot never reached uses recorded guesses
   and is named as unmeasured.
2. **Cuts are priced by the same model**, cumulatively and in the first record's order: one call per page at R0, RM
   and R1; raw subsample 30 to 15; Sonnet reader 100 to 50; repeats two extra runs to one; then, added here,
   question pages 100 to 75.
3. **Pilot.** Its ten pages are processed smallest inert text first. It ends at the soft stop if it gets there.
4. **A delivery over 150,000 tokens does not fit at any level.** No call is made; the answer is recorded as
   `does-not-fit`. If a minimal level asks for the full inert text and that does not fit, the answer stays
   `need_more`. Both count as not answered.
5. **The Sonnet reader's page is not marked for the provider's cache.**
6. **No test reaches a gateway.** The test suite points the client at a port nothing listens on. (Two test runs made
   while the operator's gateway was up sent token-count requests for synthetic test pages through it: free, no
   ledger entry, no corpus content.)

## Consequences

- The projection can be wrong where the pilot's finished pages are unlike the rest, for example if large pages draw
  longer answers. The correction factors and the rates are printed with it so that can be judged.
- If the projection is over $35 the run stops there and the cuts are the operator's choice, as the brief says.

## Re-evaluate when

The full run's ledger differs from the projection by more than a fifth on any step.
