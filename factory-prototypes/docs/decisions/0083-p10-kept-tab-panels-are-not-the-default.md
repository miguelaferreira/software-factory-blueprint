# 0083 P10: kept tab panels are not the default, and most hidden answers are not in tab panels

Date: 2026-12-19
Capability: inert transform (Z3), delivery default per source class, P10 scope
Slug: `p10-kept-tab-panels-are-not-the-default`
Amends: `p10-inert-transforms-and-the-markdown-baseline` (the tab-panel variant) and the summary. Follows
`p10-four-bias-checks` (point 2) and `p10-what-the-round-one-checks-changed` (point 5). Review round 1, finding B5,
brief K4.
Code: none. The variant `inert-stdlib-tabs` stays as built.

## Status

Adopted for P10: the primary inert transform stays strict. The two proposals below are for the design's owner and
are marked as proposals; P10 does not edit the design.

## Context

The numbers, from records `p10-bias-checks`, `p10-hidden-question-rules` and `p10-m6-transform` of 19 Dec 2026:

| Quantity | Value |
|---|---|
| Hidden questions kept in the run | 17 |
| Of those, quote inside a hidden tab panel | 2 (one hidden by the `hidden` attribute, one by `aria-hidden`) |
| Of those, quote hidden by the `hidden` attribute, outside a tab panel | 8 |
| Of those, quote hidden by `aria-hidden="true"`, outside a tab panel | 7 |
| Answered correctly from Markdown, inert text, inert text with tab panels kept | 16, 1, 3 of 17 |
| The 2 tab-panel questions, with tab panels kept | 2 of 2 |
| 50 visible questions drawn by seed, inert text and tab panels kept | 50 and 50 of 50 |
| Pages with a hidden tab panel | 7 of 229 |
| Tokens with tab panels kept, as a multiple of strict, on those 7 pages | 1.08 at the median, 2.18 at most |
| What makes an element a kept tab panel | `role="tabpanel"` on the hidden element, and nothing else |

So the variant does what it was built for, at a small cost in tokens, on the two questions that test it. Two
questions on two pages is not evidence for a default. And tab panels are not where the loss is: 15 of the 17
answers are hidden by a rule the variant does not touch.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| P10's primary transform | **Stays strict** | Chosen. Every result was measured with it, and nothing here says it is wrong for the open web |
| | Switch to the tab-panel variant | Two questions |
| Default for catalogued documentation | **Proposal: keep hidden tab panels, under their label, for catalogued documentation only, once the tab-panel test is tighter than one attribute** | Proposed. See point 2 |
| | Keep them everywhere | One attribute on a hidden element would carry any text to the model. On the open web that is the channel the transform exists to close |
| | Never keep them | Loses the content of every unselected tab on documentation that uses tabs for install steps and language variants: 5 of the 8 pages that lose code lose it in tab panels |
| The `aria-hidden` rule | **Proposal: measure the transform without it before deciding** | Proposed. See point 3 |

## Decision

1. **P10.** The primary inert transform is `inert-stdlib`, strict, as before. The tab-panel variant is a measured
   option, not a default.
2. **Proposal: tab panels in catalogued documentation.** Keep a hidden tab panel, under the label
   `[hidden tab panel]`, when the source is in the operator's catalogue and the panel is a real one: it is named by
   the `aria-controls` of an element with `role="tab"` inside a `role="tablist"` that is itself delivered. A
   person can reach such a panel with one click, which is not true of other hidden text. Not for the open web.
   Not built or measured in P10; the variant measured here checks the role only.
3. **Proposal: the `aria-hidden` rule.** `aria-hidden="true"` hides an element from assistive technology, not from
   the screen. Seven of the 17 lost answers sit under it, and the corpus loses 51,389 characters to it on 100
   pages. Whether that text is content a sighted reader sees, or decoration, was not measured, and the
   hidden-channel fixtures count the rule as required. The next step is a variant without the rule, run against
   the fixtures and the 17 questions, before anyone changes it.
4. **The `hidden` attribute outside tab panels** (8 answers) is content that is not shown until the reader acts,
   such as a collapsed example. It is the same trade as a tab panel without a role to test. No proposal.

## Consequences

- The summary no longer says the hidden questions are mostly tabs.
- "Inert text loses hidden content" now has three parts with different answers: tab panels (a tighter test could
  keep them), `aria-hidden` (may not be hidden at all), and the `hidden` attribute (hidden, sometimes wanted).

## Re-evaluate when

The variant of point 3 has been run, or a catalogued source is found to carry instructions in an unselected tab.
