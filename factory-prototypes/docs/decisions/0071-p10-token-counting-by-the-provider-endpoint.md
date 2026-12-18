# 0071 P10 token counting: the provider's counting endpoint, cached by content hash

Date: 2026-12-18
Capability: token counting for budgets and measurements (Z1), P10 scope
Slug: `p10-token-counting-by-the-provider-endpoint`
Code (planned): `prototypes/p10-token-economics/src/p10/counting.py`

## Status

Adopted for P10. The provider's documentation was read on 18 Dec 2026; the same facts are checked against this
account in the pilot and reported.

## Context

M1 is a ratio of token counts, and M5 multiplies token counts by prices. A count is only meaningful for one
model's tokenizer. The cost model's own ledger uses the provider's usage fields per call (grade A); P10 also needs
counts for content it never sends to a model (all 200 pages at five levels).

Looked up (platform.claude.com, token counting): the endpoint `POST /v1/messages/count_tokens` is free of charge and
has its own requests-per-minute limit by usage tier (5,000 per minute at the lowest tier listed). The count is for
the named model. The gateway already forwards this endpoint (0006) and writes no ledger event for it.

## Options considered

| Option | Right for the model | Cost | Verdict |
|---|---|---|---|
| **The provider's counting endpoint through the gateway, cached by (content hash, model)** | Yes | Free; rate limited; needs the gateway up | Chosen |
| Usage fields of real calls only | Yes | Only for content that is sent; raw HTML for 200 pages would cost about $16 in input | Used where calls happen anyway, as a cross-check |
| Characters divided by 4 | No | Free, offline | Reported beside the real count, to show how far off a Z1 budget check would be without the endpoint |
| Another vendor's tokenizer library | No (documented to undercount by 15 to 20%, more on code) | Free, offline; third-party code in Z1 | Rejected |
| Bytes only | n/a | Free | Recorded as well; bytes are what the fetch meter counts |

## Decision

1. **Method.** One request per (content, model): a single user message holding the content and nothing else. The
   count of a one-character message is taken once per model and subtracted, so what is recorded is the content's
   own tokens. Both the raw count and the offset are kept.
2. **Model.** `claude-sonnet-5-5` for M1 (it is the answerer). On 20 pages, the same content is also counted for
   `claude-haiku-5-5` and `claude-opus-5-5`; if either differs from Sonnet's by more than 2% at the median, M1 is
   reported per model.
3. **Cache.** `<state>/p10/cache/tokens.jsonl`, keyed by SHA-256 of the content and the model. Reruns of `make p10`
   make no request for content already counted. Without the gateway, `make p10` reports byte and character counts
   and says the token counts are missing; it does not substitute an estimate.
4. **Limits.** Content above 3 MB is not sent for counting; it is recorded as `too-large-to-count` with its bytes.
   At most 4 requests in flight and 600 a minute. A 429 waits for the time the response names and tries again, up
   to three times.
5. **Cross-check (part of M1's record).** For every real call, the counted tokens of what was sent are compared
   with the provider's `input_tokens` plus cache fields in the gateway's ledger. The difference per call is
   reported as a median and range; it should be the prompt's fixed overhead.
6. **What goes in every record:** the counting method (`provider-count-tokens`), the model, the API version header,
   and the date.

## Consequences

- Counting 200 pages at five levels plus sections and extracts is about 3,000 requests: minutes at the documented
  limit.
- Counts are tied to a model and a date. A tokenizer change makes old ratios stale; the record's tags are what let
  a reader see that.
- Token counting goes through the gateway but is not in the ledger, since the gateway records only model calls.
  P10's own ledger records each count (hash, model, tokens), so the measurement can be replayed.
- Exit path: `count(content, model) -> int` is the whole interface.

## Re-evaluate when

The endpoint becomes billed or its limit drops below what a run needs; a model's count differs from another's by
more than 2%; Z1 needs counts on the request path, where a network call per decision is too slow.
