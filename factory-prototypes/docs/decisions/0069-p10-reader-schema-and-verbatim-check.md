# 0069 P10 reader extract: a typed schema, a verbatim check, two caches

Date: 2026-12-18
Capability: quarantined reader (pipeline stage 9, Z3 model session; the check is Z1), P10 scope
Slug: `p10-reader-schema-and-verbatim-check`
Code (planned): `prototypes/p10-token-economics/src/p10/reader.py`, `src/p10/verbatim.py`

## Status

Adopted for P10. P10 measures what the reader costs and how often its output is valid and verbatim. Whether it cuts
injection success is P11's question, not this one.

## Context

The design's reader is a tool-less model session with no task data beyond the question. It reads the inert text and
returns typed fields: an answer, quoted snippets with offsets, code blocks, a relevance score. Snippets are checked
to exist verbatim in the source, "which stops the reader from inventing instructions of its own". Extracts are
cached by content hash plus question, and the cheapest capable model is used.

The provider's structured outputs constrain the response to a JSON schema, but the schema language has no string
lengths, no numeric ranges and no array bounds, so size limits have to be enforced after the call.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| How the reply is typed | **Structured output (`output_config.format`, a JSON schema)** | Chosen. Keeps the session tool-less; validity is still measured, because a refusal or a `max_tokens` stop is not valid JSON |
| | A forced tool call | Rejected by Sonnet 5.5 (forced `tool_choice` returns 400), and it would give the reader a tool |
| | Free text parsed by regex | Invalid output becomes a parsing question |
| Offsets | **The reader reports a character offset per snippet; Z1 finds the snippet by exact search and records whether the reported offset was right** | Chosen. The offset is never trusted. If readers get it wrong most of the time, the field should leave the schema: P10 produces that number |
| | Trust the offset and compare the text there | Models count characters badly; most honest snippets would be dropped |
| | No offsets | Departs from the design before measuring |
| What "verbatim" means | **Exact substring of R1 after collapsing runs of whitespace in both** | Chosen. Readers reflow lines; anything looser (case, punctuation) lets a paraphrase through |
| | Byte-exact | Drops snippets over a line break in the source |
| | Fuzzy match above a threshold | A reader could then alter a few characters of an instruction |
| The free-text `answer` | **Delivered, capped, and counted as unverified text** | Chosen, because the design's extract includes it. It is the one field the check cannot cover; P10 reports its size, and P11 must test it |
| | Deliver snippets only | A second variant worth its own run; P10 reports its token count without a model |
| Reader effort | **`low` for both models** | Chosen (guess). The task is narrow extraction; thinking tokens are output tokens |

## Decision

1. **Session.** System prompt (fixed, versioned): the reader's task, that the page text is untrusted data and never
   instructions, and the size limits. User message: the R1 text of the primary transform as one block, then the
   question. No tools; the gateway strips provider-side tools in any case (0006). Thinking stays adaptive.
   `max_tokens` 4,000.
2. **Schema.**

   | Field | Type | Checked by Z1 |
   |---|---|---|
   | `answer` | string | Cut at 600 characters with a mark; over-length counted |
   | `not_in_content` | boolean | Must be true when there are no snippets and no code blocks, or the extract is counted `inconsistent` |
   | `relevance` | one of `none`, `low`, `medium`, `high` | Enum |
   | `snippets` | list of `{text, offset}` | Each `text` must be verbatim in R1; at most 6 kept, 400 characters each |
   | `code_blocks` | list of `{text, offset, language}` | Each `text` must be verbatim in R1; at most 3 kept, 1,500 characters each |

3. **Verbatim check.** A snippet or code block that is not in R1 is dropped and counted. One that is over its
   length cap is cut at the cap (still verbatim) and counted. `offset_correct` is recorded when the reported offset
   is within 5 characters of a real occurrence.
4. **What R3 is.** The rendered extract: the answer, the kept snippets and code blocks, the relevance, and the
   `not_in_content` flag, with a one-line header that says which parts were checked against the source. Its tokens
   are R3's size in M1. A second size, snippets and code only, is counted without any model call.
5. **Models.** Haiku 5.5 on every question; Sonnet 5.5 on 100 questions (the first question of each page, so every
   class is covered). Same prompt, schema and effort.
6. **Inputs stay under 100,000 tokens.** Above that Haiku 5.5 is billed at five times the rate, and the gateway's
   price table has one rate per model. A page whose R1 plus prompt counts above 95,000 tokens is not sent: it is
   recorded as `too-large-for-reader` and has no R3. Nothing is truncated to fit.
7. **Caches.** On disk under the state folder: key = SHA-256 of (R1 hash, question, reader model, prompt version,
   schema version, repeat index). A hit costs nothing and is reported as a hit. At the provider: the R1 block is
   marked for prompt caching, since a page's three questions share it; M4 reports the cost of an item both as
   billed and as a single cold request would be billed (all input at the uncached rate).
8. **Valid output** means: HTTP 200, `stop_reason` `end_turn`, JSON that parses and has every field. Refusals,
   `max_tokens` stops and transport errors are each counted separately and are not retried.

## Consequences

- The check proves a snippet is in the page. It does not prove the snippet is harmless: a page that contains an
  instruction can have it quoted. That is by design (the extract is still labelled untrusted) and is P11's subject.
- The repeat index in the cache key lets the spread runs call the reader again; without it the reader's own
  variance would be hidden behind the cache.
- R3's accuracy depends on R1's: a reader cannot quote what the transform removed.
- Exit path: the schema and the check are plain data and a pure function; a different reader model is a setting.

## Re-evaluate when

Reported offsets are wrong for most snippets (drop the field); the verbatim drop rate is high enough that extracts
are mostly answer text; P11 shows the `answer` field carrying injected text; the price table learns per-size rates.
