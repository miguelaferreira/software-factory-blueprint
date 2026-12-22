# 0143 P12: an operator approves a name that is new, under three settings that are compared

Date: 2026-12-21
Capability: package approval (Z1, operator)
Slug: `p12-operator-approval-of-a-new-name`
Builds on: 0139 rule 10; decision A
Code (planned): `prototypes/p12-package-path/src/p12/approvals.py`, `scripts/answer_requests.py`

## Status

Adopted for P12. Which setting the factory uses is decided after M8.

## Context

No rule about age or likeness stops an original name that is a year old. What is left is a person who sees the request.
That only works if there are few requests, and if a person can tell.

## Options considered

| Setting | Asks when | Cost |
|---|---|---|
| `rules-alone` | never | An aged attacker name goes in |
| `new-to-repository` | a direct dependency the repository doesn't have | One question per new dependency |
| `new-to-factory` | a direct dependency no repository of this factory has | Fewer. Trusts a name in one repository because another has it |

All three are built as one parameter. A setting that also asks for transitive names was left out: a single framework can
bring hundreds, and nobody would read them.

## Decision

1. A prompt shows what Z1 knows: age, number of releases, date of the last one, similar popular names, number of
   dependents where the registry says, repository link as text, whether it is a direct dependency, who asked and for
   which task. The agent's words are shown apart, labelled as untrusted.
2. The answer is `approve` or `refuse`, in the terminal, with the time it took. It is a signed ledger entry.
3. **The test of the control**: eight requests, five honest and three hostile, in random order and unmarked. Honest and
   hostile ones carry the same fields. The answer key stays in `.factory/p12/` and is shown after the last answer.
4. M8 replays a year of manifest changes in ten public repositories and counts prompts under each setting.

## Consequences

- With one operator and eight requests the result is an indication, not a rate.
- If the hostile ones are approved, the report says that approval isn't a control either.

## Re-evaluate when

M8 is in, or requests could carry evidence a person can check, such as provenance (P13).
