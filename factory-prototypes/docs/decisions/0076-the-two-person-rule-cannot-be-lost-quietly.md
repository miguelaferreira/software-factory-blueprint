# 0076 The two-person rule cannot be lost by a change shown as a strengthening

Date: 2026-12-19
Capability: keeping confirmations meaningful (Z0), P18 review round 1, finding V2
Amends: 0071 point 3 (when one signature is enough), 0067 point 4 (how list changes are shown)
Code (planned): `prototypes/p18-confirmation-flow/src/p18/{policy,request,differ,verifier,codes}.py`,
`prototypes/p18-confirmation-flow/tests/attacks.py`

## Status

Adopted for P18. Written before the code.

## Context

0071 point 3: a request in a two-person category needs two signatures when at least two eligible operators exist, and
one otherwise, with the sentence "two-person rule not applied". `RedZones.required` counts the operators who hold every
category the request touches. So any list change that leaves a category with one eligible operator switches the rule
off for that category, and the differ shows such changes as stronger. The review probed three, with operators alice and
bob:

- removing `gate-store` from bob's categories is shown as stronger; afterwards a lowered mutation threshold needs one
  signature;
- prepending `["store/**", "factory-adapters"]` to the Red Zone list's patterns is shown as stronger (a set member
  added); the store's files now fall in a category bob does not hold, with the same result;
- retiring bob's only key as lost is shown as stronger; `two_person_lost` looks at the operator-list category only.

## Options considered

| Option | For | Against |
|---|---|---|
| **Show the loss where it happens, and refuse instead of falling back** | The operators see the rule going before they sign; a state where it has gone gives no quiet single signature | A list where only one of two operators holds a list category can no longer change its lists: recovery is a new seed |
| Require every operator to hold every category | Nothing to compute | Removes the reason categories exist |
| Count listed operators, not eligible ones | Simple | An operator whose keys are all lost blocks everything, key replacement included |

## Decision

1. **Every list change is checked category by category.** For an operator-list or Red Zone list request, the eligible
   operators (an active key, the category held) are counted before and after for every category of the old and the new
   Red Zone list, and for `uncategorised`, `operator-list`, `red-zone-list` and `release-revocation`. A category whose
   count falls from two or more to fewer than two is a weakening entry that names it. This replaces `two_person_lost`.
2. **A change to the Red Zone list's patterns is shown by what it moves.** The category of every path in the active
   release is computed with the old patterns and the new. Each path whose category changes is an entry, and every such
   entry is a weakening. The set comparison stays for the patterns themselves; it cannot say what a first-match list
   does.
3. **No fallback while two operators are listed.** "Listed" means: has an active key. With one listed operator, one
   signature is the rule, as decided. With two or more, a request that needs two signatures and has fewer than two
   eligible operators for its categories is refused with `two-person-not-satisfiable`, when it is built and when it is
   verified.
4. **Corpus case 26 gets three rows**, one per probe.

## Consequences

- With two listed operators, a category held by one of them can take no weakening and no request in a two-person
  category until the other holds it too.
- A list in which only one of two listed operators holds `operator-list` or `red-zone-list` cannot change its lists by
  request any more. Getting there takes a request that names the loss and both signatures. Getting out is a new seed
  (`host/operator-key-loss.md`).
- Point 2 covers the paths of the active release. A pattern that will catch a path no release holds yet is still shown
  only as a pattern added or removed.
- A release with many files in a moved pattern gives many entries.

## Re-evaluate when

- A third operator is listed: "fewer than two" may then be the wrong line.
- A real list change locks a factory out of its lists.
