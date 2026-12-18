# 0072 P10 metered model calls from a host process

Date: 2026-12-18
Capability: model gateway session for a host-side measurement (Z1), P10 scope
Slug: `p10-metered-calls-from-a-host-process`
Builds on: 0006 (gateway), 0007 (ledger), 0016 (one policy per wire format)
Code (planned): `prototypes/p10-token-economics/src/p10/gateway_session.py`, `src/p10/client.py`, `src/p10/budget.py`,
`scripts/start_gateway.sh`, `shared/factory/events.py`

## Status

Adopted for P10. No change to `shared/factory/gateway.py`.

## Context

Every P10 model call must go through the shared gateway, be metered there, and stop at $35 (pilot: $3). No P10
script may hold the provider key. The gateway was built for cells: one gateway per run, the budget kept in memory,
peers recognised by their run network. P10 is a host process that runs for days, in several steps, with restarts.

Three facts about the gateway matter here:

- The budget is checked before a call and charged after it, so calls in flight can overshoot.
- The budget lives in memory: a restarted gateway starts from zero.
- The price table has one rate per model. Haiku 5.5 costs five times more per token once a prompt is above 100,000
  tokens, and the meter would undercount there.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Who starts the gateway | **The operator, with a script that reads the key from their shell and nothing else** | Chosen. The key exists only in the gateway process |
| | The P10 harness starts it in-process | The harness would hold the key |
| Budget across restarts | **The session script sets the starting spend from its own ledger** | Chosen. The ledger is the meter, so the cap is on the ledger's total |
| | A new budget per start | A restart would reset the cap |
| | Change the gateway to persist its budget | Right in the long run; P10 must not edit shared code P18 may touch |
| Overshoot | **A soft stop in the client below the cap, sized to the calls that can be in flight** | Chosen |
| | Calls strictly one at a time | Safe, and several times slower over about 3,000 calls |
| Haiku above 100,000 tokens | **Never send it (record `p10-reader-schema-and-verbatim-check`), enforced in the client** | Chosen, as the brief allows |
| | Teach the price table a second rate | A change to shared pricing for a case P10 can avoid |
| Client library | **`http.client` to the gateway on loopback** | Chosen (0003). The gateway speaks the Messages wire format; the client is a few dozen lines |
| | The provider's SDK | Third-party code in Z1 for one POST |
| A declined call | **Recorded as `refused`; no fallback model** | Chosen. A fallback answers under a different model than the record's tags say |
| | The provider's server-side fallback | Useful in a product; wrong in a measurement keyed by model |

## Decision

1. **Session.** `scripts/start_gateway.sh` (operator step, dry run by default) starts `p10.gateway_session`: the
   shared `GatewayServer` on `127.0.0.1` only, an empty tool policy, run `p10` bound to loopback, its own ledger at
   `<state>/p10/ledgers/gateway.jsonl`, and a `Budget` whose starting spend is the sum of `model-call` costs
   already in that ledger. `--cap` is the cap on that running total: 3 for the pilot, 35 afterwards. The script
   refuses any other cap above 35.
2. **The harness holds no key.** Every P10 entry point exits at once if `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`
   or `ANTHROPIC_ADMIN_KEY` is in its environment.
3. **Client.** `POST /v1/messages` to the gateway, not streamed, API version `2026-10-21`, no beta headers, no tools,
   no sampling parameters. Models: `claude-sonnet-5-5`, `claude-haiku-5-5`, `claude-opus-5-5`. Thinking is left
   adaptive; effort is set on every call and tagged. Before sending, the client checks the worst case of the call
   (counted input at the cache-write rate plus `max_tokens` at the output rate) and refuses anything above $0.50.
   It refuses a Haiku call above 95,000 input tokens.
4. **Soft stop.** At most 4 calls in flight. The client stops starting calls when the ledger's total is within
   $2.00 of the cap (4 calls at $0.50), so the gateway's hard refusal is the second line, not the first.
5. **Retries.** 429 and 5xx: wait as told, at most twice. Anything else, including a refusal and a `max_tokens`
   stop, is an outcome, recorded once.
6. **Ledgers.** A hash-chained ledger has one writer. The gateway process writes `gateway.jsonl`; the harness writes
   `harness.jsonl` (fetch, transform, count, extract, question, answer and grade events, with content hashes and
   scores, never page text); the fetcher writes `fetch.jsonl`. Each measurement record carries the heads of the
   ledgers it read.
7. **Pilot.** 10 pages through every metered step, cap $3. `p10.project` then scales the pilot's ledger to the full
   plan step by step (calls planned over calls made, per model and step) and prints the projection with its
   per-step breakdown. At or under $35 the run continues; above, it stops and prints the cuts in order: the
   per-page call shape for R0, RM and R1; the raw-HTML subsample from 30 to 15 pages; the Sonnet reader from 100 to
   50 questions; the repeats from two extra runs to one.
8. **Not used, and named in the report:** the Message Batches API (the gateway does not forward it; it would halve
   the price of every step, since nothing in P10 needs an answer within the hour).

## Consequences

- A second gateway on the same ledger would break the chain; the session script takes a lock file.
- Spend recorded by the gateway is at the price table's rates. Cache reads and writes are priced there, so the
  ledger total is what the provider bills, to the accuracy P1's G12 measured.
- `p10-reader-schema-and-verbatim-check` loses pages above 95,000 tokens from R3; they are counted.
- Exit path: when the gateway persists budgets and knows size-dependent rates, points 1 (starting spend) and 3 (the
  Haiku guard) go away.

## Re-evaluate when

The gateway gains persistent budgets, per-size rates or batch forwarding; P10's phase 2 runs agents in cells (they
use the gateway the usual way).
