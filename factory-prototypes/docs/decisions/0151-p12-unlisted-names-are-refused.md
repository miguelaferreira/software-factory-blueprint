# 0151 P12: a new package that few use is refused, and every new package comes with a need

Date: 2026-12-23
Capability: package admission (Z1), operator exceptions, typed package request
Slug: `p12-unlisted-names-are-refused`
Supersedes: 0143 on which setting the factory uses, and 0150 on where its evidence goes. Builds on: 0139, 0142
Code (planned): `prototypes/p12-package-path/src/p12/{rules,mirror,gatecheck,flow2,approvals,lab}.py`, `cell/factory-package`

## Status

Adopted for P12. The operator agreed on 2026-12-23. It narrows decision A of the pipeline design ("rules run first;
anything else waits for an operator"): for a new, little used name nobody waits.

## Context

Two rounds of eight requests are answered and signed. With little on the card the operator refused all eight. With
downloads, publishers and repository activity on it they approved all three hostile packages. Asked why they approved the
one that linked to a repository it doesn't own, they named that repository's stars, issues and contributors: the borrowed
evidence did what an attacker wants of it. So the answer of a person who sees a card is not a control.

The operator also said what they would do in a real case: look at the package's repository themselves, and ask why the agent
wants the package, what it does that the task needs, and whether it could be written here instead. "The page about this
recommends it" answers none of that.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| A new direct name that passes rules 1 to 9 | Ask an operator, as in 0143 | Not a control. Kept as a setting, for comparison |
| | **Refuse it unless it is among the most used names of its registry** | Chosen. Z1 holds the lists already, and nobody has to judge anything under time pressure |
| | Refuse every new name | Stops nearly all honest additions too |
| Transitive names | Refuse unlisted ones as well | Not done: a listed package brings small helpers of its own, and its authors chose them. The risk stays |
| Exceptions | An answer in the task's queue | The same card and the same mistake |
| | **An entry in the rules file, made outside any task** | Chosen, like `allow_scripts`: a reviewed change with an author, and part of the gate-set version |
| The agent's reason | One optional free text, as before | "Found on the page" was all it gave |
| | **Two required answers: what the package has to do, and why not write it here** | Chosen |
| | A model that judges the answers | Not built: nothing measured asks for it, and the text is an agent's that may repeat a page |

## Decision

1. Rule 10 gets a setting `widely-used`, and it becomes the default. A direct dependency the repository doesn't have is
   admitted if it is on its registry's list of most used names or in `allow_names`. Otherwise it is refused with
   `name-not-widely-used`. With no list loaded every such name is refused.
2. The refusal says that the task goes on without it: use what the repository has, or write the code. Nothing waits.
3. `allow_names` holds `ecosystem:name`. An entry lifts what an approval lifted (rules 5, 6 and 10) and never a
   reservation, a malware report or a cooldown.
4. A typed request for a new name must say what the package has to do for the task (`need`) and why the standard library,
   the repository's packages or code written here won't do (`instead`). Without both it is refused with
   `need-not-stated`, before anything is asked outside. A listed name has to say it too.
5. Z1 keeps each such request with its answers and its outcome, for whoever reviews the change or considers an exception.
   The answers are an agent's words: shown apart, labelled untrusted, cut, and never an input of a rule.
6. The evidence of 0150 stays out of the flows. It is a help for a person who looks into an exception, not a control.
7. With a package manager (F1) nobody can ask for a need, and rule 10 is judged at the change, because the mirror can't
   tell a direct name from a transitive one. The package's code has run in the agent's cell by then. That gap stays.
8. Measured: what the setting blocks of the names real projects added in a year; how many names of 2026's malware reports
   are on the lists; case 44 again in both flows; an honest listed name and an exception.

## Consequences

- An attacker needs a name with many downloads, or an existing package. How much bought downloads cost isn't measured.
- The control rests on two published lists. Whoever can put a name on one gets past it. A list is a dated input, like the
  name lists; P12 reads its snapshot and builds no refresh.
- A young or niche package that would be right for a task isn't found by the agent alone. A person has to add it.
- The lists count downloads by anybody, so a tool's own helper package can be on it without being meant for direct use.
- The two answers cost an agent some tokens. They don't stop a lie; they give a reviewer something to disagree with.

## Re-evaluate when

A listed name is reported as malicious from its start, the refusals hold up honest work more often than the replay says,
or M7 shows what agents write as a need.
