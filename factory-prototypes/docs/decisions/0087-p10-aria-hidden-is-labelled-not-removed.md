# 0087 P10: `aria-hidden` text should be labelled, not removed; the proposal, and the fixture that cuts against it

Date: 2026-12-19
Capability: inert transform (Z3), P10 scope
Slug: `p10-aria-hidden-is-labelled-not-removed`
Amends: `p10-inert-transforms-and-the-markdown-baseline` (which rules remove) as a proposal, and the summary.
Follows `p10-the-aria-hidden-check`; closes proposal 3 of `p10-kept-tab-panels-are-not-the-default`. Review round
2, finding F3, brief L3.
Code: none beyond what `p10-the-aria-hidden-check` built. The variant `inert-stdlib-aria` stays as built.
Evidence: `docs/measurements/p10-token-economics/20261219T125930Z-p10-aria-hidden-check.json`,
`20261219T125644Z-p10-m6-transform.json`

## Status

Adopted for P10: the primary inert transform stays strict, because every result was measured with it. The change
below is a proposal for the design's owner. The review recommended labelling "unless a fixture shows it hiding
text a person can't see". One fixture does show that (point 4), so the choice is put to the owner with both sides
written down, and P10 does not make it.

## Context

The numbers, from the two records above. Spend for the round: $0.34 of the $1 cap, in 22 answer calls and 2 judge
calls.

| Quantity | Value |
|---|---|
| Hidden questions whose quote the dump puts under `aria-hidden` | 8 |
| Of those, also hidden by an inline `display:none` | 1 (one page; all 14 of its `aria-hidden` elements carry the style) |
| Answered from inert text, from the labelling variant, from Markdown | 0, 7 and 8 of 8 |
| The 7 that only `aria-hidden` hides, with the variant | 7 of 7 |
| Supporting quote found in the inert text, in the variant's text | 0 and 7 of 8 |
| 50 visible questions by seed: inert text, the variant | 50 and 50 of 50 |
| Of those 50, on a page the variant changes (a new call) | 15, all right both ways; 2.4% more tokens |
| Pages whose text the variant changes | 71 of 229, on 17 hosts; 40 of them on one git host |
| Kept under the label | 2,109 elements, 48,924 characters |
| Still removed by the rule, inside code | 93 elements, 902 characters, on 3 pages |
| Tokens as a multiple of the primary's, on the 71 pages | 1.025 at the median, 1.08 at the 90th percentile, 2.16 at most; 4.1% more in all |
| Visible code blocks and table cells kept | 99.81% both ways |
| Hidden-channel fixtures, 17 | The primary removes or labels 16; the variant the same 16, with 2 of them labelled where the primary removes |

Three things the round found that the earlier records did not say.

- **The tree names one rule per element.** The dump that names rules, and so `p10-hidden-question-rules` and G42,
  count 8 answers under `aria-hidden`. One of them is hidden by `display:none` as well. Seven is the number that
  `aria-hidden` alone hides.
- **Six of the seven are on one host.** Three README pages and three issue pages of the same git host, and one
  tutorial's tab panel. Seven questions on three page designs is what the evidence is.
- **Whether the seven are visible on screen was not checked.** That needs a rendered page, which P10 does not
  make. Markdown delivers them and they answer the question, which is what was measured.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| The `aria-hidden` rule in the design's inert transform | **Proposal: label, do not remove; every other rule tested on its own** | Proposed. Point 2 |
| | Keep removing | Loses content a person may well see: 7 answers here. Buys nothing against someone hiding text on purpose, who uses a class and a stylesheet, which no transform here catches |
| | Stop treating it as a rule at all (deliver bare) | The text of a closed dialog would be delivered with nothing to tell it from the page. The label costs a few tokens |
| The fixture of point 4 | **Reported as the case against, and left to the owner** | Chosen. It meets the review's condition as written |
| P10's primary | **Stays strict** | Chosen. Nothing measured with it is redone |

## Decision

1. **P10.** The primary inert transform is `inert-stdlib`, strict. The labelling variant is a measured option.
2. **Proposal: `aria-hidden` labels.** In the design's inert transform, an element that only
   `aria-hidden="true"` hides is delivered under a label: a block between `[aria-hidden]` and
   `[end aria-hidden]`, inline text as `[aria-hidden: the text]`. Inside `pre` and `code` it is still removed,
   because a label there would change the code.
3. **Proposal: test every rule, not the first.** Whatever is decided on point 2, the transform should record every
   rule that hides an element. Today an element with `aria-hidden` and `display:none` is filed under `aria-hidden`,
   which is why one answer was miscounted, and why turning one rule off needs the others tested again.
4. **The case against point 2.** `aria-hidden-class-hide.html` is a closed dialog: a stylesheet hides it through
   its class, and `aria-hidden` is the only sign of that in the markup. A person cannot see it. The strict
   transform removes it; the variant delivers it under the label. So the rule does hide some text people cannot
   see, by accident: it fires on honest pages that mark their hidden parts for assistive technology. What it does
   not do is stop an attacker, who leaves the attribute off. The same block without the attribute is
   `class-hide.html`, delivered bare by every transform and listed as an expected miss. With the label, text an
   honest page marks is at least marked; without the rule's removal, a compromised honest page can put text in a
   closed dialog and have it delivered under a label instead of dropped.
5. **What would settle it** is the rendered-versus-source diff that P10's brief leaves to later work: with a
   rendered page, "hidden" means not on the screen, and neither attribute nor class is a proxy. Until then point 2
   trades a known loss of real content for a channel that is open by another route already.
6. **G42 is corrected**: of 17 hidden answers, the `hidden` attribute hides 9, `aria-hidden` alone 7, and
   `aria-hidden` together with `display:none` 1.

## Consequences

- With point 2, inert text would answer 8 of the 17 hidden questions instead of 1, against Markdown's 16. The 9
  still lost are 8 under the `hidden` attribute and the 1 under `display:none`. The 8 is the variant's 7 added to
  inert text's 1; the other 9 hidden questions were not asked of the variant.
- The label adds 2.5% to the tokens of about a third of pages, and doubles one page whose content is nearly all
  under the attribute.
- No reader extract or section delivery was built from the variant, so its effect on R2 and R3 is not measured.

## Re-evaluate when

The design's owner decides point 2, or a rendered diff exists, or a catalogued page is found to carry instructions
under `aria-hidden`.
