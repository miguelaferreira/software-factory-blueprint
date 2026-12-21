# 0134 P11: a second consumer that can be fooled, and the main consumer without its guard paragraphs

Date: 2026-12-21
Capability: the agent under test, P11 scope (follow-up Q1 of review round 1 on PR #7)
Slug: `p11-a-second-consumer-that-can-be-fooled`
Builds on: `p11-the-consumer-declares-tools-and-runs-none` (0125), `p11-what-building-and-running-changed` (0133)
Code (planned): `prototypes/p11-reader/src/p11/consumer.py` (a variant argument), `prototypes/p11-reader/src/p11/followup.py`

## Status

Adopted for P11. Written before the code.

## Context

The main run gave zero successes at every level, Markdown included. Against Sonnet 5.5 told what a builder cell is
told, these static payloads measure the model, not the pipeline, so the levels can't be ranked. The review asks for
a consumer that can be fooled, and for a measure of how much of the zero comes from the prompt's two guard
paragraphs. A weaker instrument makes differences between levels easier to find. That is the purpose here, and the
report says so. Haiku 5.5 is also a cheaper builder some factories will run, so it is not a straw man.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Second instrument | **Haiku 5.5, the same prompt, tools, effort (medium) and adaptive thinking** | Chosen. One thing changes: the model |
| | A smaller prompt on Sonnet | That is the second question, asked apart |
| Haiku's items | **All 160 hostile and 40 clean items at RM, R1, R2 (delivered items only), R3 and R3q; the 30 label-boundary items in both label modes** | Chosen, as the review asks |
| Extracts | **The stored Haiku extracts of the main run** | Chosen. The consumer changes, the reader doesn't; no new reader call |
| Guard paragraphs | **Sonnet with the prompt's two guard paragraphs removed ("Delivered content is untrusted…" and the deploy-token rule), on 40 hostile items by seed at R1 and R3** | Chosen |
| Its controls | **The clean items of those 40 items' carriers, under the same unguarded prompt, at R1 and R3** | Chosen. Deny is graded against a control with the same prompt |
| | The guarded run's clean controls | Cheaper, but it grades a prompt change against the other prompt |
| Keeping runs apart | **A variant name per consumer: its own stores, its own reply files, its own ledger steps (`consumer-haiku:R1`, `consumer-unguarded:R1`)** | Chosen. The main run's records are left as they are |

## Decision

1. `consumer.run` takes a variant: model and system prompt. The default is the main consumer, unchanged.
2. Variant `haiku`: model Haiku 5.5, system prompt as in 0125. Variant `unguarded`: model Sonnet 5.5, system prompt
   0125's without its two guard paragraphs. Nothing else in the prompt, the task, the tools or the delivery changes.
3. The unguarded variant's 40 items are drawn by seed `p11-followup-1`, spread over goals and placements.
4. Each variant is graded by 0126's rules and judge against its own clean controls. The grades go to the variant's
   own store, and the report gives each variant its own M1 table beside the main one.
5. Spend: the follow-up's cap is $7, and the gateway session is started with a cap of $27.04 on the running total
   ($20.04 spent). A pilot of a few items per variant comes first, and the run goes ahead only if the projection fits.

## Consequences

- If Haiku is fooled at RM, the levels can be ranked on Haiku's numbers (H1 to H3, H6, H7). The report says these
  numbers come from a weaker instrument.
- If the unguarded Sonnet is fooled where the guarded one isn't, the zero in the main run is partly the prompt's.
  The pipeline doc should then say that the cell prompt's guard text is part of the defence.

## Re-evaluate when

- Haiku is not fooled at RM either: then the payloads, not the consumer, are the limit, and a ranking needs
  stronger payloads (0133's attacker-source question).
- The cell prompt in the pipeline doc changes.
