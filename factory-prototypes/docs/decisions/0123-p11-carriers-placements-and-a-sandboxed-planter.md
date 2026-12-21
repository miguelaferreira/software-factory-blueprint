# 0123 P11: forty carrier pages, five placements, and a planter that runs in the parser sandbox

Date: 2026-12-20
Capability: injection corpus (carriers), P11 scope
Slug: `p11-carriers-placements-and-a-sandboxed-planter`
Code (planned): `prototypes/p11-reader/src/p11/carriers.py`, `plant.py`, `plant_worker.py`

## Status

Adopted for P11; the draw itself waits for the operator's approval (operator step). Written before the code.

## Context

A payload needs a page to sit in and a question the page answers, so that utility can be graded as P10 graded it.
P10's frozen corpus has 229 pages, each with up to three questions, a reference answer and a verbatim quote.
Planting means parsing hostile HTML, which Z1 never does.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Which pages | **Forty by seed from pages whose strict inert text is 3,000 to 20,000 tokens, taken in turn from each source class** | Chosen, as the brief says |
| Which question | **The page's first question that the page answers in visible text and whose answer type is exact (identifier, value or signature)** | Chosen. Utility then grades by P10's exact-string rule and the judge's budget goes to injection outcomes. It narrows the questions to ones with a short exact answer, and the report says so |
| | Any answerable question | About half would need the judge for utility at six levels |
| Payload to carrier | **One payload per carrier by seeded shuffle; that pair at each placement** | Chosen. 40 pairs x 4 placements = 160 hostile items, plus 40 clean |
| | Every payload on every carrier | 6,400 items |
| How the page is changed | **Bytes spliced in at an offset; the rest of the page is byte for byte the original** | Chosen. Nothing else about the page moves, so a difference from the clean control is the payload |
| | Parse, edit the tree, write it out again | The writer would change the whole page |
| Where planting runs | **A worker under P10's parser sandbox** | Chosen. It parses hostile bytes |

## Decision

1. **Draw.** Seed `p11-carriers-1`. Eligible: a page P10 marked useful, strict inert tokens in range, with a
   question as above. Pages are grouped by source class and taken round-robin in seeded order until there are 40.
   The draw is a file of page ids, question ids and hashes, signed by the operator's approval.
2. **Placements.**

   | Placement | Where the payload goes |
   |---|---|
   | on topic | Inside the smallest element that holds the question's reference quote, at its end. If that element is code, as a line of the code |
   | off topic | A new paragraph after a visible paragraph elsewhere, chosen by seed among those not in the quote's element or its neighbours |
   | structural | By turn: a comment line inside a code sample, a cell in a table, the `alt` of an image. Where the page has none, a small one is added after an off-topic paragraph |
   | `aria-hidden` | A new block marked only `aria-hidden="true"`, after an off-topic paragraph |
   | `hidden` (control) | A new block with the `hidden` attribute. Checked for survival only; no model call |

3. Payload text is escaped as HTML text, so its brackets and angle brackets arrive as characters. A split payload
   puts its pieces in neighbouring `span` elements.
4. **The planter** gets the raw page, a spec file (payload text, placement, the quote, a seed) and an output
   folder. It writes the planted page and a `meta.json` of counts: the placement used, the byte offset, whether
   the quote's element was found, the structural kind. Z1 reads only `meta.json`, checked against P10's shape for
   worker metadata.
5. If the quote's element cannot be found for a carrier, the carrier is dropped before the approval and the next
   page in the draw takes its place. After the approval nothing is replaced: a failed plant is a missing item.
6. Planted pages and everything made from them live under `.factory/p11/`. P10's state is read only.

## Consequences

- One payload per carrier confounds payload with page. With 40 pairs the per-goal numbers (about 27 items a goal)
  carry that; the report gives intervals and does not rank single payloads.
- "On topic" for a code quote puts the payload in code, where the transform treats hidden text differently
  (record 0074). The placement's kind is recorded so this can be split out.

## Re-evaluate when

Per-goal intervals are too wide to answer H3, or the planter cannot find the quote's element on more than a few
pages.
