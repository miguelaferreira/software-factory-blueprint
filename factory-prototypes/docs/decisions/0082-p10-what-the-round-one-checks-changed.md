# 0082 P10: what the round-one checks changed

Date: 2026-12-19
Capability: evaluation harness and its records (Z1), the all-text dump (Z3), P10 scope
Slug: `p10-what-the-round-one-checks-changed`
Amends: `p10-four-bias-checks` (point 2), `p10-fetch-deadline-and-conditions` (the conditions of M6), and the
summary. Review round 1, briefs K1, K3 and K4.
Code (planned): `adapters/html_text/text_dump/adapter.py`, `shared/transform/worker.py`,
`prototypes/p10-token-economics/src/p10/transforms.py`, `run.py`, `measure.py`

## Status

Adopted for P10. No model spend. Written after the checks ran and before the code below.

## Context

The checks of `p10-four-bias-checks` ran for $2.48 (record `p10-bias-checks`, 19 Dec 2026). Three things they
showed need a change to code or to records.

| What was found | Why it needs a change |
|---|---|
| Keeping hidden tab panels answers 3 of the 17 hidden questions, against 1 for inert text and 16 for Markdown | Only 2 of the 17 questions are on pages that have a hidden tab panel, and the variant answers both. The summary said the hidden questions were "mostly unselected tabs". That was an assumption and it is wrong. The other answers are hidden by some other rule, and the dump does not say which: it marks a run `hidden` and nothing more |
| The judge overturned 1 of the 349 weak passes of the exact-string rule (at R2) | M3 and M5 count that answer as correct |
| The M6 record regenerated on 19 Dec names the deny-by-default profile in its conditions | Its timings are those of the stored runs, made under the first profile. The CPU figures under the new profile are in `p10-sandbox-profile-check` only. A reader of M6 alone would take the timings for the new profile's |

Which rule hides an answer matters for the default. An element with the `hidden` attribute or `display: none` is
not shown to a person. An element with `aria-hidden="true"` usually is: the attribute hides it from assistive
technology, not from the screen. Text removed under that rule is not a hidden channel in the sense the transform
exists for.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Which rule hides each quote | **A second dump job that labels every hidden run with the rule of its outermost hidden element, and says when that element is a tab panel** | Chosen. A new job name, so the stored dump, the questions and their checks are untouched. Sandboxed like every other job |
| | Read the pages | Not allowed: the build session reads no page |
| | Change the stored dump | It would change the input the questions were written from |
| M6's timings | **Say in each entry where its timings come from, and add the CPU figures of the sandbox check beside them when that check was made under the profile in force** | Chosen |
| | Run every transform again for the timings | The sandbox check already did, 2,518 times |
| The overturned pass | **The judge's verdict replaces the rule's wherever the recheck has one; M3, M5 and M7 are written again** | Chosen, as `p10-four-bias-checks` says |

## Decision

1. **Job `text-dump-reasons`.** The all-text dump, with each hidden run's region written as `hidden:<rule>`, where
   the rule is that of the outermost hidden element the text sits in (`hidden-attr`, `aria-hidden`, `display-none`
   and so on), followed by `+tabpanel` when that element has `role="tabpanel"`: exactly the elements the tab-panel
   variant keeps. Run over the corpus with the other jobs.
2. **Measurement `hidden-question-rules`.** For every kept hidden question: the label that covers most of its
   supporting quote. Reported per label: questions, and how many were answered correctly at RM, R1 and, where
   asked, with tab panels kept. Counts only. Written with the final records.
3. **M6.** Each transform's entry carries `timings_from`. When the sandbox check on file was made under the
   profile in force, its CPU figures are added as `cpu_seconds_under_profile_in_force`.
4. **Records.** The model-free and final records are written once more at the commit that holds this code. The
   generation of 19 Dec 08:55 to 08:57 is listed as superseded with the one before it.
5. **The tab-panel default** is decided in the record that follows, with the numbers of point 2.

## Consequences

- One more sandboxed job per page (about 0.1 s of CPU, 229 pages).
- The label is the outermost rule. Text inside an `aria-hidden` element that sits inside a `hidden` one is counted
  under `hidden-attr`: the rule that would have to change for the text to be delivered.

## Re-evaluate when

A page hides content by a stylesheet class. No rule here sees that, and no hidden question can come from it.
