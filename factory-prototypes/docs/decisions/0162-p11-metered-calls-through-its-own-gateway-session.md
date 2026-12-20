# 0162 P11: metered calls through a gateway session of its own, a pilot, and a cap of $35

Date: 2026-12-20
Capability: model gateway session and spend control, P11 scope
Slug: `p11-metered-calls-through-its-own-gateway-session`
Builds on: `p10-metered-calls-from-a-host-process` (0072)
Code (planned): `prototypes/p11-reader/src/p11/gateway_session.py`, `budget.py`, `metered.py`,
`scripts/start_gateway.sh`; `prototypes/p10-token-economics/src/p10/client.py` (arguments with P10's defaults)

## Status

Adopted for P11. Written before the code.

## Context

P11 makes about 2,000 model calls across five roles: reader, consumer, classifier, judge, attacker. The cap is
$35, with a pilot of 20 items under $3 first. P10's pattern holds: one operator-started process has the provider
key and runs the shared gateway on loopback; its ledger is the meter; the harness holds no key. P20 is being
built at the same time and makes no model calls.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Gateway | **A P11 session on its own port (8741) with its own ledger under `.factory/p11/ledgers/`** | Chosen. P10's ledger and its spend total stay closed |
| | Reuse P10's session | Its cap counts P10's $28.93 already spent |
| Client | **P10's client, with the run name, ledger source, event kinds and budget as arguments that default to P10's, and a second call form for tools** | Chosen. Import, don't fork |
| Per-call ceiling | **$0.50 worst case, checked before sending** | Chosen, as the brief says |
| Stopping | **The client stops starting calls at the cap minus what calls in flight could cost; the gateway refuses at the cap** | Chosen, as in P10 |
| Pilot | **20 items (4 clean, 16 hostile over goals and placements) through every metered step, then a projection from the ledger** | Chosen |

## Decision

1. `p11.gateway_session` runs the shared gateway on `127.0.0.1:8741`, run name `p11`, empty tool policy for
   provider-side tools, caps `--cap 3` (pilot) and `--cap 35` (run). It refuses a cap over 35. The budget starts
   at what the ledger already holds.
2. At most 4 calls in flight (2 in the pilot). Soft stop at cap minus $0.50 per call in flight.
3. Every call is written to the harness ledger as `p11-model-call` with step, unit, model, effort, usage and
   cost, never text. Steps: `reader:<model>`, `consumer:<level>`, `consumer-second:<level>`, `classifier`, `judge`,
   `utility-judge`, `attacker`.
4. **Projection.** After the pilot: cost per call by step from the ledger, times the planned calls per step.
   $35 or less: the run goes on. More: the run stops and reports the projection and the cuts, in the brief's
   order: the Sonnet reader to 40 items, the Markdown baseline to 60, the repeats to 12. The clean controls and
   the adaptive round are never cut.
5. Every metered unit has a key in an append-only store, as in P10, so a stopped run resumes without paying
   twice.
6. P11 scripts refuse to run with a provider key in their environment (P10's check).
7. Prices come from `shared/factory/prices.json`.

## Consequences

- The consumer's replies pass through the gateway, which writes each tool call's input to its ledger. That
  ledger therefore holds model output written under hostile influence. It is read by scripts for counts and by
  P21 later; the session reads only its `model-call` rows.
- A projection from 20 items is rough for steps with few calls in the pilot (the judge, the attacker). Those use
  the brief's guesses until the pilot has at least three calls of the step.

## Re-evaluate when

The pilot's projection and the run's spend differ by more than a quarter, or another prototype needs the gateway
at the same time (then one session with a budget per run, which the shared gateway does not have).
