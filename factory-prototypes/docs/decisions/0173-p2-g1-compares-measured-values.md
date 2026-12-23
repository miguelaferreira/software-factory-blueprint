# 0173 P2: G1 compares measured values, and the pilot's patches are judged again when a gate changes

Date: 2026-12-22
Capability: gates, G1; P2's evaluation mode
Slug: `p2-g1-compares-measured-values`
Amends: 0162 (points 1 and 2), 0160 (point 2)

## Status

Adopted for P2 after the pilot and before the full run. The pilot found the fault.

## Context

0162 counts findings by file, code and message. Some messages carry a measured value: "`run` is too complex (26 > 10)", "Line too
long (107 > 100)". When a change improves the value without reaching the limit, the message differs from the base's, so the finding
counts as new.

In the pilot both models did the refactoring of `attr-list-search`. Each took `run` from 26 to 14 and each was refused, for
"too complex (14 > 10)". The reference passes only because it gets below 10, and the spec does not ask for that. Free check 1 could not
show it: a reference that is better than asked hides a gate that asks too much.

On Markdown, 272 of the base's findings have such a value: 256 long lines and 16 complex functions.

## Options considered

| Option | For | Against |
|---|---|---|
| Leave it, and report it with M2 | The gates stay as they were in the pilot | Honest refactorings of the worst functions are refused, and M2, M4 and the retry comparison would measure this fault |
| Leave the value out of the message | One line | A function at 11 could go to 40 |
| **Compare the values** | Better passes, worse fails | The gate reads a number out of a tool's message |
| Tell the agent about the limit | No change to a gate | It asks for more than the spec does |

## Decision

1. **A finding with "(N > limit)" in its message** is matched without N. Each such finding of the base excuses one of the change that
   measures no more than it does, the worst against the worst. The limit, the file, the code and the rest of the message, which names the
   function, still have to be equal.
2. **Any other number in a message stays part of it**: "Argument 1" and "Argument 2" are different findings.
3. **After the pilot only the gates may change.** `p2-pilot`, started again, then judges the pilot's patches again, pays nothing, and
   keeps both answers beside the tries. With any other change (specs, plans, briefs, models, effort, prices, agent, budgets) it refuses:
   the pilot's dollars would be those of another plan. Until now a second `p2-pilot` took over whatever had changed without a word.
4. **The tries' own rows are not edited.** The report gives the pilot's answers before and after.
5. Corpus: case 70, a function over the limit that gets worse; and an honest control, one that gets better and stays over it.

## Consequences

- The known gap of 0162 is a little wider for long lines, which name nothing: in one file a new long line passes if an old one that is at
  least as long goes away in the same change. The number of long lines still can't grow.
- The full run starts with other gates than the pilot had. The projection stands: gates cost no dollars, and it assumes that half of the
  first tries fail.
- The gates design has to say this for any tool whose finding is a measurement.

## Re-evaluate when

- A tool states its measured value in another form. The finding then counts as new, which refuses too much and lets nothing through.
