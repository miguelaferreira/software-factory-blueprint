# 0139 P12: admission rules as data, each with a stable refusal code

Date: 2026-12-21
Capability: package admission (Z1)
Slug: `p12-admission-rules-as-data-each-with-a-code`
Builds on: 0138; decisions A and C of the pipeline design
Code (planned): `prototypes/p12-package-path/src/p12/rules.py`, `rules.json`, `shared/factory/events.py`

## Status

Adopted for P12. The numbers marked (guess) are swept in M4 and M6.

## Context

Decision A: rules run first and admit automatically; the rest waits for an operator. An agent has to understand a
refusal, and a measurement has to compare settings. Both need rules that are data and refusals that are codes.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Form | **A pure function from facts, a rules file and a time to a verdict** | Chosen. The same function runs live, in the backtest and at a past date |
| | Checks spread over the mirror | Can't be replayed |
| Several rules fail at once | **The first in a fixed order gives the code; all are recorded** | Chosen. The order goes from what never changes to what time lifts |
| Similarity | **Normalised form, one edit, and known affixes against the most-used names** | Chosen: cheap, explainable. M6 says if it earns its place |
| | An embedding or a learned score | No reason to give, no measurement asks for it |

## Decision

| Order | Code | Rule | Starting value | What lifts it |
|---|---|---|---|---|
| 1 | `name-reserved` | The name is in a scope or prefix the operator marked as internal | empty list, fixture values in tests | nothing |
| 2 | `name-not-on-registry` | The name isn't in the local name list (0140) | - | the next list |
| 3 | `known-malicious` | The advisory feed names the version, or the whole package, as malicious | - | the feed |
| 4 | `version-withdrawn` | The verdict was withdrawn after admission, or the registry removed or yanked the version | - | an operator |
| 5 | `name-history-short` | First release younger than the limit, or fewer than two releases | 30 days (guess) | an operator, or time |
| 6 | `name-resembles-popular` | Close to a more-used name, and not itself on the popular list | top 1,000 (guess) | an operator |
| 7 | `install-script` | The archive declares a script the installer would run, and the package isn't on the allow list | empty allow list | an operator, per package |
| 8 | `no-built-package` | No wheel for the cell's platform (Python) | wheels only | an operator, per package |
| 9 | `cooldown-active` | The version is younger than the cooldown and not admitted by the fast path (0141) | 7 days (decision C) | time, or the fast path |
| 10 | `new-to-repository` | A direct dependency the repository doesn't have yet, under the settings of 0143 | `rules-alone`, `new-to-repository`, `new-to-factory` | an operator |

1. A verdict is `admitted`, `refused` or `pending`. Only rule 10 gives `pending`. A refusal an operator can lift is
   also put in the operator's queue, but the agent isn't told to wait for it.
2. A refusal names an **alternative** when the mirror has one: for rules 7, 8 and 9 the newest admitted version in the
   range asked for, else the newest admitted version; for rule 6 the popular name.
3. Rules 1 to 9 apply to every package in a resolved tree, rule 10 to direct dependencies.
4. An operator's approval is for one name (rules 5, 6, 10) or one name and version (7, 8), is signed into the ledger
   and never covers rules 1, 3 or 9.
5. A refusal is a ledger event from the mirror. It isn't a containment attempt (0014).

## Consequences

- An aged, original name with several releases passes rules 1 to 9. That is a known gap, a corpus case and the reason
  for rule 10.
- "Fewer than two releases" refuses honest packages that published once and are finished. M6 counts them.

## Re-evaluate when

M4 or M6 puts a rule above 2 % false refusals, or M3 shows that new names need a longer cooldown than new versions.
