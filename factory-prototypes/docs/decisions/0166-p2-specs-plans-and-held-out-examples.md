# 0166 P2: eight specs, plans from patterns, and examples no agent sees

Date: 2026-12-22
Capability: intake, P2 scope
Slug: `p2-specs-plans-and-held-out-examples`
Builds on: 0090 (presence keys), 0161 (repositories), the intake design

## Status

Adopted for P2. Written before the code.

## Context

P2 needs specs small enough to approve in half an hour, plans that are not a variable of their own, and a way to tell work that
is accepted from work that is right.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Plans | A planner agent | Another cost and another source of error; P22's subject |
| | **Fixed patterns, one per kind of spec, applied by a script** | Chosen |
| Approval | One signature over all specs | A person would sign eight things at once |
| | **One presence signature per spec, over its canonical bytes** | Chosen |
| Correctness | A reviewer agent | P17's subject |
| | **Held-out examples, and ten diffs judged by the operator** | Chosen |

## Decision

1. **A spec** is one JSON file with its kind, size, repository, clauses (id, one sentence, visible examples), what is out of
   scope, risk and ceiling. Its hash is over the encoding of 0091.
2. **Eight specs, twenty tasks**, as the brief lists them. The operator approves each with a presence signature over its hash. No
   paid call starts without all eight. The build session signs none; tests use software keys, which a paid run refuses.
3. **Plans** come from the kind: feature (tests, build, docs), feature with a new API (interface first), fix (failing test, build),
   refactor (characterisation, refactor). Each task lists what it needs, the paths it may touch and its clauses.
4. **References.** Each task has a reference solution as a patch on what comes before it. It must pass the gates in its place.
5. **Held-out examples**, five to ten per spec, are test files run in a gate cell against accepted work. All pass on the
   reference. For a feature or a fix at least one fails on the base; for a refactor all pass there too.
6. **What agents never see.** References and held-out examples stay in the prototype's folder. No task text, workspace or
   rejection report holds any of them, and a test searches what is sent for them.
7. A held-out result is a label for M9. It is never a gate and never reaches an agent.

## Consequences

- The specs, references and held-outs have one author. An ambiguity that author missed looks like an agent's mistake in M9, so
  each held-out failure is read before it is counted.
- Whether a feature is new to Markdown was checked against 3.11.4 and its documentation, not against every extension there is.

## Re-evaluate when

- P16 makes held-out tests a gate, or P22 writes the plans.
