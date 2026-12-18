# 0075 P10: tables that omit end tags, and escapes in the yardstick

Date: 2026-12-18
Capability: HTML to text (pipeline stage 6, Z3), P10 scope
Slug: `p10-tables-that-omit-end-tags`
Amends: `p10-inert-transforms-and-the-markdown-baseline` (point 4), `p10-hidden-text-inside-code` (point 3)
Code: `shared/transform/htmltree.py`, `shared/transform/retention.py`, `prototypes/p10-token-economics/src/p10/transforms.py`

## Status

Adopted for P10. Written after the second model-free run (records at commit `e4b8109`) and before any token count
or model call.

## Context

After record `p10-hidden-text-inside-code`, the yardstick said the stdlib transform kept 99.2% of visible code
blocks but only 94.6% of table cells, and that 14 pages accounted for all of it. A sandboxed check that reports tag
names and counts only showed two causes:

1. **The tree builder nested rows inside rows.** HTML lets `</td>`, `</tr>` and `</thead>` be left out. On a new
   `<tr>`, the builder closed only the innermost open cell, not the row, so the next row became a child of the
   previous one, and the table renderer, which reads cells from rows and rows from sections, never saw it. One
   documentation site writes its tables this way; one of its pages lost 655 cells.
2. **The yardstick took an escape for a loss.** The transform writes a pipe inside a cell as `\|`. The yardstick
   compared the cell's text with the delivery character for character, so every cell with a pipe counted as lost.

The first is a loss of real content from the inert text. The second is a fault of the measurement.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Implied end tags | **Opening an element closes every open element of its listed kinds up to the boundary, outermost included** | Chosen. It is what HTML's rule says for rows, cells, list items and definition terms |
| | Make the table renderer search for rows at any depth | Hides the wrong tree instead of fixing it; hidden-ness is read from the same tree |
| | A conformant HTML5 parser | Third-party code for the factory-owned transform; still the right long-term answer (known gap in the transforms record) |
| Escapes | **Backslashes are removed from both sides before comparing** | Chosen. Markdown escapes are not a loss; a backslash in real content is removed from both sides alike |

## Decision

1. `htmltree` closes, on opening `li`, `dt`, `dd`, `tr`, `td`, `th`, `thead`, `tbody`, `tfoot` or `option`, every
   open element of the kinds that element ends, up to the nearest enclosing list, table or select.
2. The yardstick removes backslashes from the reference and the delivery.
3. Cache versions are raised for the three stdlib transforms, the dump (it reads hidden-ness from the same tree) and
   the yardstick. The M1, M2 and M6 records at `e4b8109` are superseded by the next run.

## Consequences

- A hidden row that is not closed no longer swallows the rows after it, and a visible unclosed row no longer hides
  a hidden one's boundary. Both directions were possible before.
- **What this says about the approach:** the two faults found so far in the factory-owned transform were both found
  by a yardstick that does not trust the transform's own account, on real pages, not by its fixtures. A
  factory-written parser of hostile HTML needs a conformance corpus as well as a hostile one.

## Re-evaluate when

The yardstick shows another page class losing cells or code; a conformant parser is admitted for the stdlib
transform's tree.
