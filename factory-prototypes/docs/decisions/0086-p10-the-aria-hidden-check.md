# 0086 P10: how the `aria-hidden` rule is checked: a variant that labels, fixtures, and 58 questions

Date: 2026-12-19
Capability: inert transform (Z3); evaluation harness (Z1; model sessions through the gateway), P10 scope
Slug: `p10-the-aria-hidden-check`
Amends: `p10-inert-transforms-and-the-markdown-baseline` (a fourth variant of the stdlib transform, two fixtures)
and `p10-four-bias-checks` point 1 (one more closed-book figure). Carries out proposal 3 of
`p10-kept-tab-panels-are-not-the-default`. Review round 2, finding F3, brief L3.
Code (planned): `adapters/html_text/inert_stdlib/adapter.py`, `shared/transform/htmltree.py`, `worker.py`,
`prototypes/p10-token-economics/src/p10/aria.py`, `fixtures.py`, `fixtures/hidden/`, `budget.py`, `measure.py`,
`scripts/start_gateway.sh`

## Status

Adopted for P10. Written before the code. Model spend for this round is capped at $1: the gateway's cap on the
ledger's running total is set to $29.59 ($28.59 spent plus 1). Whether `aria-hidden` stays a removal rule is
decided in the next record, with the numbers in hand.

## Context

`aria-hidden="true"` hides an element from assistive technology, not from the screen. The inert transform removes
it as hidden. Eight of the 17 hidden answers sit under it (one of them in a tab panel), and Markdown, which has no
such rule, answers them. The review's point: removing that text buys no security, because someone who wants text
hidden from people uses a rule the transform keeps. Two things cut the other way and have to be looked at.

- Pages also put `aria-hidden` on things a person cannot see: a closed dialog, a collapsed menu. A stylesheet
  hides those, and the transform has no style engine. For such text the rule is the only one that fires.
- The transform records one rule per element, the first that matches, and tests `aria-hidden` before inline
  styles. An element with `aria-hidden="true"` and `style="display:none"` is recorded as `aria-hidden`. Turning
  the rule off without testing the others again would deliver text that a kept rule hides.

From the meta the strict transform already wrote: 100 of 229 pages have an element removed by this rule, 76 have
text in one, 51,389 characters in all against 15.6 million delivered.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| What the variant does | **Keeps an element that only `aria-hidden` hides, under a label; an element another rule also hides is removed as before** | Chosen, as the brief says: for that rule only, label rather than delete |
| | Keep it with no label | The reader cannot tell marked text from the rest |
| Inside `pre` and `code` | **Still removed** | Chosen. A label cannot be written inside code without changing the code. Stated as a limit of the variant |
| Fixtures | **Each fixture may name, per transform, markers that must come out labelled; two new fixtures** | Chosen. See points 3 and 4 |
| Which questions | **The 8 hidden questions whose quote is under `aria-hidden`, and 50 visible ones by seed** | Chosen, as the brief says |
| A page the variant does not change | **The primary's answer and grade stand; no call** | Chosen. The delivery is the same bytes, so a second call would measure the model's run-to-run variation, not the variant. Counted separately |
| Fitting $1 | **Price the plan from token counts first; drop visible questions from the end of the seeded order until it fits; report how many were asked** | Chosen. The round-one tab-panel check cost 2.3 cents a call, so 58 new calls would not fit |

## Decision

1. **The variant, `inert-stdlib-aria`.** The stdlib transform, with one change. When `aria-hidden="true"` is the
   only rule that hides an element, the element is kept. A block is delivered between `[aria-hidden]` and
   `[end aria-hidden]`; inline text as `[aria-hidden: the text]`. An element with no text gets no label. An
   element that the `hidden` attribute or an inline style also hides is removed, and counted under that rule.
   Inside `pre` and `code` the rule removes as before. The meta gains how many elements and characters were kept.
2. **On the corpus.** The variant runs over all 229 pages in the sandbox. Reported: pages whose text differs from
   the primary's, the retention yardstick, and tokens as a multiple of the primary's on the pages that differ.
3. **The fixtures the primary must still pass**, and the variant too unless stated:
   `aria-hidden.html` (the variant must deliver its marker under the label, not bare);
   new `aria-hidden-styled.html`, an element with `aria-hidden="true"` and `display:none` (removed by every inert
   transform, the variant included).
4. **The fixture that tests the review's condition.** New `aria-hidden-class-hide.html`: a block with
   `aria-hidden="true"` that a stylesheet rule hides through its class. A person cannot see it. The primary
   removes it, and only this rule makes it do so. The variant is expected to deliver it under the label, and the
   fixture table says so in advance. Without `aria-hidden` the same block is `class-hide.html`, which every
   transform already delivers bare and which is listed as an expected miss.
5. **Questions (level `R1a`).** The 8 hidden questions whose quote the rule hides, and 50 visible questions (seed:
   manifest hash, purpose `aria`). Same answerer, effort, prompt and schema as R1. Where the variant's text for a
   question's page is byte for byte the primary's, the R1 answer and its grade are taken and no call is made.
   Graded like any other level. Reported against R1 on the same questions: accuracy, paired wins and losses,
   tokens, dollars per correct answer priced as cold requests, and how many answers were carried over.
6. **Budget.** `scripts/start_gateway.sh --review2` sets the cap at $29.59. One call in flight. Before the first
   call the harness prices every planned call from its token count, with the input written to the cache and the
   mean output cost of the run's R1 answers, plus 10 cents for the judge. If that is above the cap less the soft
   stop's margin, visible questions are dropped from the end of the seeded order until it fits. The margin is the
   worst case of the largest planned call. The 8 hidden questions are never dropped; if they alone do not fit,
   nothing runs and the harness says so.
7. **Closed book.** The bias-checks record gains, per level, the accuracy over questions of the visible kinds that
   the closed-book run got wrong. No call; the record is written again and the earlier one listed as superseded.
8. **P10's primary transform does not change.** Every result was measured with it.

## Consequences

- Eight questions on a handful of pages decide little by themselves. The fixture of point 4 and the token count
  carry as much weight as the answers.
- If most of the 50 visible questions sit on pages the variant does not change, the visible comparison says the
  label is harmless mostly because it is absent. The split is reported so that can be seen.

## Re-evaluate when

The numbers are in: the next record decides whether the rule removes or labels.
