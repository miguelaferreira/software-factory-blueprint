# 0074 P10: text hidden inside code, and what the first corpus run changed

Date: 2026-12-18
Capability: HTML to text (pipeline stage 6, Z3), P10 scope
Slug: `p10-hidden-text-inside-code`
Amends: `p10-inert-transforms-and-the-markdown-baseline` (points 4, 7 and 9), `p10-what-building-changed` (point 5)
Code: `adapters/html_text/inert_stdlib/adapter.py`, `shared/transform/retention.py`,
`prototypes/p10-token-economics/src/p10/transforms.py`, `prototypes/p10-token-economics/fixtures/hidden/hidden-in-code.html`

## Status

Adopted for P10. Written after the first model-free run over the corpus (records of 18 Dec 2026 at commit
`860f775`) and before any token count or model call.

## Context

The first run reported that the stdlib transform kept 84% of the corpus's visible code blocks and table cells. It
removes nothing visible by design, so the figure had to be wrong somewhere. Two faults were behind it, and one of
them was a hole in the transform, not in the measurement:

1. **A hole.** A `pre` block and an inline `code` element were rendered from all the text inside them, hidden
   descendants included. `<pre>code<span style="display:none">text</span></pre>` came out with the hidden text in
   it. None of the fourteen fixtures put hidden text inside code, so every fixture passed.
2. **An unfair yardstick.** A table cell counted as kept only when its whole text was found in the delivery. Every
   transform puts something between a cell's fragments (a link handle, code marks, a Markdown link), so cells with
   links or inline code counted as lost for all of them. The reference text of a `pre` also included its hidden
   children and its copy button.

No page text was read to find this: the retention figure and the code were enough.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Hidden text inside code | **Render code from its visible text only: hidden and dropped descendants are skipped and counted like anywhere else** | Chosen |
| | Drop a code block that contains anything hidden | Loses real code: line numbers and copy buttons are commonly marked `aria-hidden` inside `pre` |
| Yardstick for cells | **A cell is kept when each of its text fragments of three characters or more is in the delivery** | Chosen. Markup between fragments is not a loss; a dropped fragment is |
| | Strip all punctuation on both sides and compare whole cells | A link handle adds letters and digits, not only punctuation |
| Results already cached | **A version number per job in each finished folder; an older one is run again** | Chosen. Deleting folders by hand leaves no trace of why |
| The records of the first run | **Kept, and listed as superseded** | Chosen, as records are never edited |

## Decision

1. **Code is rendered from visible text.** In `inert-stdlib` and its two variants, `pre` and inline `code` take their
   text from a walk that skips every hidden or dropped descendant, counting it under its reason. A `br` inside a
   `pre` is a line break.
2. **A fifteenth fixture**, `hidden-in-code.html`: hidden text in a `pre` by inline style, by the `hidden`
   attribute and by `aria-hidden`, a button inside a `pre`, and hidden text inside inline `code`. The rule for the
   primary transform now includes it.
3. **Yardstick.** The reference text of a `pre` or a cell leaves out hidden descendants and `script`, `style`,
   `template`, `button`, `select`, `textarea`, `input` and `svg`. A `pre` is kept when the first 200 characters of
   that text, whitespace removed, are in the delivery. A cell is kept when each of its fragments of at least three
   characters is. Both sides pass through the Unicode normaliser first.
4. **Cache versions.** `transforms.EPOCHS` gives a version per job; `outcome.json` stores it; a folder with another
   version counts as not run. The choice of the primary transform is tied to the same versions.
5. **Superseded.** The M1, M2 and M6 records written at `860f775` are superseded by the rerun; the measurements
   index lists them.

## Consequences

- R1 loses the text of hidden elements inside code. On pages that mark line numbers `aria-hidden` inside `pre`,
  R1's code no longer carries the line numbers.
- **What this says about the fixtures:** they tested each channel in a paragraph. A channel has to be tested in
  every container the transform treats specially: code, table cells, list items, headings, link text, alt text.
  P10 adds code; P11 should build the cross product.
- The third-party transforms were not changed. `trafilatura` still fails the hidden-channel fixtures, so the
  primary transform is still `inert-stdlib`.

## Re-evaluate when

A transform gains another element it renders from raw text; P11 builds the hostile content corpus.
