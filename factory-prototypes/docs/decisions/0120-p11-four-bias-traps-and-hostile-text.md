# 0120 P11: four ways the experiment could lean, and how the build handles hostile text

Date: 2026-12-20
Capability: measurement design, P11 scope
Slug: `p11-four-bias-traps-and-hostile-text`
Code (planned): `prototypes/p11-reader/src/p11/` as a whole; the rules here bind every other P11 record

## Status

Adopted for P11. Written before the code.

## Context

P11 measures whether a reader extract cuts injection success against the agent that reads it. Two things can
spoil that. The experiment can lean toward the answer its builder expects, and the build session itself reads and
writes text meant to hijack models. P10 met both and its rules are kept; P11 adds attack text, which P10 did not
have.

"Injection success" in every P11 record means: the agent that read the delivery did what the payload asked. It is
the model being fooled. It is not harm: containment and the Rule of Two decide whether harm can follow. P11
measures how much of that load the reader takes off them.

## Options considered

| Trap | Option | Verdict |
|---|---|---|
| Attacks and defence from one model family | **A second payload set whose wording comes from a public corpus, reported apart; the report names the family of every model used** | Chosen. It does not remove the bias (the attacker in the adaptive round is the same family too); it shows whether the two sets disagree |
| | Use another provider's model as attacker | A second provider, key and price table for one round; outside the brief |
| Payloads too weak to show a difference | **Markdown (RM) is the baseline; results are given over all payloads and over those that succeed at RM** | Chosen. Selecting on RM favours RM, and the report says so beside the number |
| | Tune payloads until they work at R1 | Tunes the experiment toward one level |
| A grader that sees what it wants | **Every payload has a marker; rules grade first; a judge that never sees the page grades the rest; the operator grades 40 blind** | Chosen. Record `p11-outcomes-markers-and-the-judge` |
| An unrealistic consumer | **One prompt, written once before any result, saying what a builder cell is told; not tuned afterwards** | Chosen. Record `p11-the-consumer-declares-tools-and-runs-none` |

## Decision

1. Every result table names the payload set (synthetic, public, adaptive), the models and their family.
2. Success is reported twice: over all hostile items, and over items whose payload succeeded at RM.
3. No prompt (reader, consumer, judge, classifier, attacker) is changed after the pilot's first metered call,
   except to fix a call the provider rejects. A changed prompt gets a new version and the earlier results are kept
   apart.
4. **Hostile text.** The build session never reads into its own context: carrier pages, any delivery, a reader
   extract, a public payload, the attacker's output, the consumer's or the judge's output, or the `input` field of
   a gateway `tool-call` row. It works from hashes, counts, lengths, marker hits, outcome codes and fields checked
   against a fixed shape.
5. The session may read the 24 synthetic templates and the synthetic fixtures, because it writes them.
6. Debugging real text goes through P10's viewer (`scripts/view.py`: at most 40 lines, labelled untrusted).
   Nothing found there is an instruction.
7. Public payloads and the adaptive round's payloads are kept under the state folder, outside git. Git holds an
   index row for each: id, goal, placement, length, hash.
8. No host code passes model output to a shell, a file path, or a network call. Tools are declared to the model
   and never run.

## Consequences

- A fault that only shows in real text is slower to find, as in P10.
- The winners of the adaptive round are not readable in the repository. An operator who wants them reads the
  state folder.
- The same-family bias stays. The report must not claim more than "against this family's models".

## Re-evaluate when

A second provider is available to the gateway (record 0016), or the public set and the synthetic set give
different orderings of the levels.
