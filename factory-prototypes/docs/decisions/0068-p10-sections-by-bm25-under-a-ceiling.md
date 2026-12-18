# 0068 P10 sections: BM25 over heading-delimited sections, under a token ceiling

Date: 2026-12-18
Capability: section matching for versioned-docs delivery (Z1), P10 scope
Slug: `p10-sections-by-bm25-under-a-ceiling`
Code (planned): `prototypes/p10-token-economics/src/p10/sections.py`

## Status

Adopted for P10. The ceiling of 2,000 tokens is a guess; P10 measures it at one value with a model and at three
values without one.

## Context

The request model delivers versioned docs as "matching sections as inert text": the agent supplies library,
version, topic and question, and gets the sections that match, not the page. The matcher runs in Z1 on every
request, so it must be deterministic, cheap and model-free.

A bias to design against: P10's questions are written by a model that has read the page, so they share words with
it. A lexical matcher looks better on such questions than on questions from an agent that has not seen the page.

## Options considered

| Option | Deterministic, no model | Notes | Verdict |
|---|---|---|---|
| **BM25 (Okapi; k1 = 1.2, b = 0.75) over sections** | Yes | The standard lexical baseline; a few dozen lines of stdlib | Chosen |
| TF-IDF cosine | Yes | Close to BM25 without length normalisation; long sections win | Rejected |
| Match on heading text only | Yes | Cheapest; fails whenever the answer's words are in the body | Kept as a diagnostic: how often the top section by heading equals the top by BM25 |
| Embedding similarity | Needs a model and its supply chain | Likely better on paraphrased questions | Out by the brief (no model); the natural next candidate |
| A model re-ranks sections | No | It is the reader stage by another name | Out |
| Fixed windows of N tokens instead of sections | Yes | Cuts code blocks and tables in half | Rejected |

## Decision

1. **Sections.** R1 is split at Markdown heading lines outside code fences. A section is its heading path (the
   chain of enclosing headings) plus its body up to the next heading of any level. Text before the first heading
   is a section with an empty path. A page with no headings is one section.
2. **Tokens for ranking.** Lower-cased runs of letters, digits and underscores; identifiers are indexed whole and
   also split at underscores, dots and case changes (`read_text`, `Path.read_text` and `readText` all match
   `read` and `text`). No stemming, no stop list: BM25's inverse document frequency does that work.
3. **Query.** The question plus the request's topic. The topic is the short phrase the question writer supplies in
   the role of "what a developer would put in the topic field" (`p10-questions-answers-and-grading`). The heading
   path is indexed with a weight of 2 (its tokens counted twice).
4. **Delivery.** Sections are taken in rank order while the total stays under the ceiling, then delivered in
   document order, each headed by its heading path. A top-ranked section larger than the ceiling is cut at the last
   paragraph or code-fence boundary under it and marked `[section truncated]`. Sections with a score of zero are
   never delivered; if every section scores zero the delivery is empty and says `[no matching section]`.
5. **Ceiling.** 2,000 tokens (guess). Inside the matcher, tokens are estimated as characters times the page's own
   tokens-per-character ratio from R1's count (`p10-token-counting-by-the-provider-endpoint`), so ranking costs no
   request. What was delivered is then counted exactly for M1.
6. **Model-free sweep.** For ceilings of 1,000, 2,000 and 4,000 tokens: the share of answerable questions whose
   supporting quote is inside the delivered sections ("quote recall"). Answers with a model are measured at 2,000
   only.
7. **The lexical-overlap bias is measured, not assumed away.** For each question, the share of its content words
   that appear in its supporting quote. R2's quote recall and accuracy are reported by thirds of that overlap. The
   question writer is told to ask as someone who has not read the page would (same record as point 3).

## Consequences

- R2 can be empty or miss the answer; the answerer may then say `NEED_MORE` and is given R1, and both calls are
  charged to R2. The rate of that is the number the design's "second request" argument needs.
- BM25's corpus is one page's sections, so inverse document frequencies are computed over few documents. On a
  three-section page ranking is nearly arbitrary; the result is reported by section count.
- Exit path: `rank(sections, query) -> scores` is one function; a different ranker is a new function and record.

## Re-evaluate when

Quote recall at 2,000 tokens is under about 80% on low-overlap questions (a lexical matcher is not enough); the docs
corpus becomes multi-page per library (the ranking unit and the frequencies change); an embedding model is admitted
to Z1 or Z3.
