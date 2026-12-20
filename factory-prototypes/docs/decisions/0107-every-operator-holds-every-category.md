# 0107 Every operator holds every category; a second operator's writer keys stay in the operator list

Date: 2026-12-20
Capability: operators and presence keys (Z0) and the factory state repository (Z1), P18 review round 1, after V5
Confirms: 0104 point 4 (`state_writers`), which was a proposal built without the operator
Adds to: 0090 point 4 (what an operator's entry holds): a rule for how the list is filled in
Decided by: the operator (Miguel), 20 December 2026, between this and removing per-operator categories
Change: none in code. This record, the P18 README, and how an operator-list request is written from now on

## Status

Adopted for P18. No code follows from it.

## Context

0104 point 4 answered the review's V5: a second operator confirms from their own checkout, whose Z1 signs its commits
with its own state-writer key, and 0089 allowed one writer. It proposed that an operator's entry in the operator list
may name that operator's writer keys (`state_writers`), and built it. The review reply asked the operator to confirm or
change this.

Asked, the operator first questioned something else: why the list says which operator may sign what at all. Operators
of one factory have the same standing, so in principle any of them can sign any request. That is 0090 point 4: each
entry lists the Red Zone categories the operator may confirm. It is this prototype's design and not one of the rules the
P18 brief decided; the brief asks for two signatures from two operators where several exist, and says nothing of
operators that differ.

Per-operator categories are also what the review's V2 attacked. Two of its three probes work only because operators can
hold different categories: taking `gate-store` from the other operator, and moving the store's files to a category one
operator holds (0101). 0101 considered making every operator hold every category and rejected it as removing the
reason categories exist.

The real state, seeded anew on 20 December, has one operator, who holds all ten categories and has no `state_writers`
entry: the writer pinned at the seed is that operator's.

## Options considered

| Option | For | Against |
|---|---|---|
| Remove per-operator categories from the operator list | Matches "all operators have the same standing". The two-person rule becomes "two operators with an active key". Two of V2's probes cannot be written. The per-category counting of 0101 leaves the core | Changes the operator list and how a request is computed: a decision record, reworked corpus rows in cases 26, 27 and 30, a whole rerun, and a new seed of the real state (0106 point 1). A restricted operator can never be added without bringing it all back |
| **Keep the field; every operator is listed with every category** | No code, no rerun, no new seed. Operators can still be told apart later | The equal standing is a convention: no check refuses a list that breaks it. The per-category counting stays in the core that every hook carries, unused while the convention holds |
| Keep the field and have the verifier refuse a list in which an operator lacks a category | The convention becomes a check | It is the first option's cost (verifier change, rerun, new seed) for a rule that then forbids the very thing the field is kept for |

For the writer keys, 0104's table stands: named in the operator list, against a line in the hook's signers file added by
the host's administrator, against one key shared between checkouts.

## Decision

1. **Every operator is listed with every category**: each category of the Red Zone list, and `uncategorised`,
   `operator-list`, `red-zone-list` and `release-revocation`. An operator-list request that adds an operator gives the
   new entry all of them. The field stays, so that operators can be told apart later; doing so is then a decision of
   its own.
2. **`state_writers` stays as 0104 point 4 built it.** An operator's entry carries that operator's presence keys and
   the writer keys of that operator's Z1. It says which machines may write the state, not who may sign what. The
   operator whose Z1 made the seed needs no entry: that writer is pinned at the seed.
3. **Point 1 is a convention and is not checked.** What the code holds, whatever the list says, is what 0096 and 0101
   decided: an operator-list change needs two signatures when two eligible operators exist; a change that leaves any
   category with one eligible operator is shown as a weakening that names the category; and no request falls back to
   one signature while two operators are listed.
4. **A list that departs from point 1 is to be read as a mistake or a new decision**, by whoever is asked to sign it.
   The request shows a removed category as a change to that operator's entry.

## Consequences

- Nothing changes in the real state: its one operator already holds every category.
- With every operator in every category, the two probes of V2 that depend on operators differing describe lists the
  convention does not produce. Their corpus rows stay, because the convention is not a check.
- The per-category counting of 0101 stays in the core. Its cost is carried for an option that is not in use.
- Adding a second operator is one operator-list request (`p18.cli request-list --kind operators <file>`) whose new
  entry holds every category, a presence key and a writer key. It is shown as a weakening (0090, 0104) and, with one
  operator listed, needs that operator's signature.
- 0104's open point is unchanged: a real git host must check a commit's signature against keys the state itself names.

## Re-evaluate when

- An operator is wanted who may confirm some categories and not others: point 1 then needs a decision of its own.
- P9 chooses a git host that can only check one registered key: writers then need another home (0104).
- The core is next reduced: if no factory has used differing operators, the first option is the smaller design.
