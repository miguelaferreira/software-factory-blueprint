# 0092 Every field has a direction; what has no rule is a weakening; a weakening is shown as the corpus cases it lets through

Date: 2026-12-18
Capability: policy-aware differ and corpus replay (Z1), P18 step 4
Code (planned): `prototypes/p18-confirmation-flow/src/p18/{differ,rules,replay}.py`
Relates to: 0030 and 0035 (what a gate set is), 0057 (the network exceptions), T10 and T11 of the gates doc

## Status

Adopted for P18. Written before the code.

## Context

T10 is a weakening that looks harmless. The operator cannot be asked to know what `g3.mutation.min_mutable_share`
going from 0.5 to 0.4 lets through. The decided rule: a weakening is shown as gate attack corpus cases that would now
merge, listed first.

## Options considered

| Question | Options | Verdict |
|---|---|---|
| Fields without a rule | Neutral by default | A new field, or one the differ's author forgot, weakens silently |
| | **Weakening by default** | Chosen. M5 counts how many fields that covers, so the table's gaps are visible |
| Code changes | Classify by content (comments, formatting) | "A comment change" is corpus case 25's label. A parser that decides what is only a comment is itself a gate to attack |
| | **Any byte of runner, adapter, hook, harness or image code is a weakening** | Chosen. It costs a replay per code release (M3) |
| Showing a weakening | The numbers | What T11 exploits |
| | **Replay the corpus against the candidate; list the cases that now merge** | Chosen (decided rule) |
| Replay cost | Replay every request | Strengthening changes do not need it |
| | **Replay weakening requests only; cache by candidate gate-set version and runtime; 15 minutes per runtime** | Chosen |
| A weakening in small steps | Judge each request alone | Three small steps, each plausible |
| | **Each step is flagged, and the request also shows the diff against the oldest release of the last 30 days** | Chosen (the window is a guess) |

## Decision

1. **Rules** (`rules.py`, a table, no code per field): for each store file a list of field patterns with a kind:
   - a number where lower is stricter (size limits, the suppression budget, run caps, timeouts that bound an attacker)
     or where higher is stricter (the mutation threshold, `min_mutable_share`, shadow files);
   - a set where more entries is stricter (protected path classes, suppression markers, secret patterns, shadowed
     names) or where more is weaker (dependency allowlists, what a task type unlocks, a tier's path list);
   - a list of required gates per tier (a gate removed is weaker, one added is stronger);
   - fixed: any change is a weakening (a test command, an ecosystem, a lock path, a tool configuration, a tool lock);
   - neutral: only fields that no gate reads (`about` texts).
2. **Defaults.** A field with no rule, a new file, a removed file, a file that does not parse, a type that changes, and
   any change outside `store/` (code, harness, image recipe, lock, image digest, host tool version) are weakening,
   with the reason `no-rule`. Nothing in the tree is neutral by being unknown.
3. **Network exceptions (0057).** A new entry, a later `expires`, a changed `test` id (it may be broader) or a changed
   repository key is weakening. A removed entry or an earlier `expires` is stronger. A changed `owner` or `reason` is
   neutral and shown.
4. **The operator and Red Zone lists.** A new operator, a new key, a category added to an operator, a category or path
   removed from the Red Zone list, a lower signature count, a longer expiry, looser health thresholds: weakening.
   Their opposites: stronger. A revocation is stronger.
5. **A request is weakening if any entry is.** Stronger entries do not offset it. The flags are listed first, each with
   the field, the old and new value and the reason.
6. **Replay.** Before a weakening request is built, Z1 runs the gate attack corpus (P14's, P15's and P18's cases and
   controls) against the candidate tree, on each runtime, through real cells, the gate runner, the merge function and a
   remote, inside a test state repository seeded with the candidate. A case that the suite reports as not stopped by the
   gate it names is listed in words from the corpus catalogue ("with this change, case 13 merges: a patched test
   framework passes G2"). A replay stops at 15 minutes per runtime; cases not reached are listed as not replayed. The
   result is cached by candidate gate-set version and runtime, and logged in the ledger.
7. **When no corpus case covers a weakening**, the request says so, flag by flag. Where a consequence can be computed
   it is shown: for a network exception, G2's verdict on that repository's base without the entry and with it.
8. **The cumulative diff** is the same differ run between the candidate and the oldest release that was active in the
   last 30 days. It is part of the core, so the verifier recomputes it.

## Consequences

- A code release always needs a replay and, with two operators, two signatures. That is intended to make factory
  releases batches (the release train), not a stream of small ones.
- "Weaker" is a judgment the table's author made per field. M5 reports the table against the fields that exist. A rule
  that has the direction wrong is a hole the corpus replay may or may not show.
- The replay shows what the corpus knows. A weakening that opens a hole no case exercises reads "no corpus case covers
  this", and the operator is back to reading the number.
- The replay's result is evidence, not core (0091): a verifier cannot recompute it without cells.

## Re-evaluate when

M3 shows replays hitting the cap routinely; M5 shows most fields falling to `no-rule` (the table is then decoration);
P16 moves thresholds often enough that per-field consequences need their own cases.
