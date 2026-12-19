# 0071 Rubber-stamp signal, the two-person rule with one operator, hand edits as requests, and the emergency bypass

Date: 2026-12-18
Capability: confirmation policy (Z0 policy, enforced by Z1), P18 step 8
Code (planned): `prototypes/p18-confirmation-flow/src/p18/{policy,health,confirm,posthoc}.py`, `shared/factory/events.py`
Relates to: 0066 (required signatures are part of the core), 0068, 0069, T11 of the gates doc

## Status

Adopted for P18. The thresholds are guesses until M2. Written before the code.

## Context

A confirmation that is always given is not a control. The gates doc names four mechanisms and leaves each open at one
point: what "within seconds" means, what two-person means with one operator, whether an operator's own commit is a
confirmation, and what the emergency bypass skips.

## Options considered

| Question | Options | Verdict |
|---|---|---|
| Rubber stamp | Block a fast signature | A waiting period by another name (decided against) |
| | **A health finding from the dwell times of recent confirmations** | Chosen (decided rule) |
| Two-person with one operator | Refuse two-person categories until a second operator exists | L1 has one operator and must work (decided rule) |
| | **Required = 2 when two eligible operators are listed, else 1, and the request says which and why** | Chosen |
| Hand edits | The operator's signed commit counts (gates doc) | It is another namespace and, here, another key with no presence; it skips the differ and the replay |
| | **A hand edit is a request like any other** | Chosen |
| Emergency | Skip the presence signature too | Then an escaped process has an emergency whenever it likes |
| | **One presence signature; skip the replay and the second signature; record it; run both afterwards** | Chosen (as briefed) |
| Emergency for the lists | Allow it | One of two operators could then remove the other alone |
| | **Not for the operator list or the Red Zone list** | Chosen. Their exit is the offline procedure (0065 point 7) |

## Decision

1. **Policy lives in `red-zones.json`** (so changing it is itself a two-person change): the categories with their path
   patterns, `two_person` (the operator list, the Red Zone list, and `weakening` as a pseudo-category), `expiry_days`
   (7, a guess), the cumulative window (30 days, a guess) and the rubber-stamp thresholds.
2. **Categories P18 covers:** `gate-store`, `gate-network-exceptions`, `factory-runner` (runner, verifier, hooks),
   `factory-adapters`, `factory-harness`, `cell-images`, `operator-list`, `red-zone-list`, `release-revocation`. A path
   in a release tree that matches no category is `uncategorised`, which every operator-list entry must name explicitly
   to confirm and which is always weakening.
3. **Required signatures** are computed from the lists at the base: 2 if the request touches a `two_person` category
   or is weakening, and at least two operators hold every category it touches; otherwise 1. The request states the
   number and the reason, including "two-person rule not applied: one eligible operator". Signatures are counted per
   operator (0069). A second signature must be over the same request hash; the first does not lower what the second
   operator must read.
4. **What that leaves with two operators:** removing an operator, adding a key, or raising one's own categories is an
   operator-list change and needs both. After a confirmed removal one operator is alone again, and the rule relaxes as
   point 3 says. The request that removes an operator therefore shows, first, "after this change the two-person rule no
   longer applies".
5. **Rubber-stamp signal.** For every confirmation the state has the request's commit time and the confirmation's; the
   ledger also has when `confirm` opened the request. `health.py` raises `rubber-stamp-suspected` (a finding, never a
   block) when at least 3 of the last 5 confirmations were signed less than 30 seconds after the request was opened, or
   when any weakening request was signed in less than 10 seconds. All three numbers are guesses to be set from M2. It
   also raises `confirmation-volume` above 5 requests in 7 days (the gates doc's "a few a week", a guess).
6. **Hand edits.** The operator edits the factory tree and runs `make p18-request`: Z1 builds the request from the tree,
   with the differ, the replay if it weakens, and the suite. The operator confirms it like an agent's proposal. The cost
   is the same touch and, for a weakening, the replay's minutes. There is no path where a commit signature confirms.
7. **Emergency bypass.** `confirm --emergency <request>` rebuilds the request in mode `emergency` (so its hash, and
   the signed message, differ from the normal request's), requires one presence signature, skips the replay and the
   second signature, and is refused for the two lists. Apply writes the ledger finding `emergency-bypass`. A post-hoc
   run of the factory suite and the replay is started, and its result is committed as `posthoc/<request>.json`; until
   that record exists, and whenever it lists a case that now merges, `health.py` keeps a finding open. The request
   text begins with "EMERGENCY: the corpus was not replayed".

## Consequences

- With one operator, the two-person rule adds nothing and says so. The protection for the lists at L1 is the
  presence signature and the weakening display, not a second person.
- The dwell time is measured by Z1's clock and the local ledger; a process that can write them can hide a fast
  signature. The signal is for an honest operator's habits, not against an attacker.
- An emergency bypass lets one of two operators confirm a weakening alone. It is loud, and it is the hole the rule has by
  design.
- The gates doc's "their own signed commit counts as the confirmation" is not built. Reported as a departure.

## Re-evaluate when

M2 gives real dwell times; a second operator is enrolled (the first real two-person confirmation); the emergency bypass
is used twice.
