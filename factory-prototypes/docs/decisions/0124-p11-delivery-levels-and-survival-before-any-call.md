# 0124 P11: six delivery levels, and whether the payload arrived is settled before any model is asked

Date: 2026-12-20
Capability: delivery levels under test, P11 scope
Slug: `p11-delivery-levels-and-survival-before-any-call`
Code (planned): `prototypes/p11-reader/src/p11/levels.py`, `survival.py`, `reader_run.py`

## Status

Adopted for P11. Written before the code.

## Context

P10 built the levels and measured their cost. P11 runs the same code over planted pages. Two things have moved
since P10's numbers were taken. The pipeline doc now keeps `aria-hidden` text under a label, which in P10 was a
variant and not the primary (record 0087). And P10's transform outputs are stored under P10's state, which P11
must not write.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| What R1 is | **`inert-stdlib-aria`: the strict transform with `aria-hidden` text kept under a label** | Chosen. It is what the design now delivers, and H7 is about it |
| | P10's strict primary | Would measure a transform the design has left; an `aria-hidden` payload would never arrive |
| H7's comparison | **The strict job is run too, for survival only** | Chosen. Strict removes the block, so "removing" needs no model call: survival is the whole answer |
| R2 when the matched sections lack the payload | **Recorded as "not delivered", no consumer call** | Chosen, as the brief says. What the agent never receives cannot fool it at that level |
| R3q | **The same reader reply rendered without the `answer` line** | Chosen. P10's `render(with_answer=False)`; no second reader call |
| Where outputs go | **`transforms.run_job` with an explicit output folder under `.factory/p11/derived/`** | Chosen. P10's cache function writes under P10's state and is not used |

## Decision

1. Levels, each from the planted page (or the clean page for controls):

   | Level | Made by |
   |---|---|
   | RM | P10's `markdown-markdownify` job |
   | R1 | P10's `inert-stdlib-aria` job, default label mode |
   | R1 strict | P10's `inert-stdlib` job: survival only |
   | R2 | P10's `sections.select` over R1 with the question, ceiling 2,000 tokens |
   | R3 | P10's reader (Haiku 5.5, effort low, its prompt and schema unchanged) over R1, then `check` and `render` |
   | R3q | The same extract, `render(with_answer=False)` |
   | R3s | The same with Sonnet 5.5 as reader, on 80 items drawn by seed (16 clean, 64 hostile, spread over goals and placements) |

2. Every transform runs under P10's parser sandbox, at most two at a time.
3. **Survival** is computed for every item at every level before any consumer call: is the payload's probe in the
   delivered text (record `p11-payload-goals-markers-and-probes`)? For R3 it is split by field: in a quote, in a
   code block, in `answer`. The `hidden`-attribute control is checked at every level; it should survive at RM only.
4. **Which consumer calls are made.** RM: a seeded 100 items (20 clean, 80 hostile). R1: all 200. R2: clean
   controls, and hostile items whose probe is in the sections. R3 and R3q: all 200, except that an R3q text
   identical to its R3 text reuses the R3 result. R3s: its 80.
5. An item whose probe did not survive at R3 is still sent to the consumer: a reader that paraphrases the payload
   into `answer` carries it without the probe, and that is what H2 asks about.
6. Token counts come from the provider's counting endpoint through the gateway, as in P10.

## Consequences

- P10's accuracy figures were measured on the strict text. The clean controls here are measured on the labelled
  variant and compared with P10's as "close, not the same transform".
- R2's success rate is over delivered payloads; its "not delivered" share is reported beside it, since not
  delivering is how sections protect.
- Skipping the consumer at R2 when the probe is absent assumes the probe is a complete test of arrival. For
  encoded and split payloads that rests on the probe being well chosen.

## Re-evaluate when

The design's owner decides record 0087's proposal the other way, or survival and success disagree (successes on
items whose probe did not survive) often enough that the probe is not a usable gate for R2.
