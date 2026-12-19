# 0074 "Signed fast" is under 15 seconds; the other thresholds stay guesses

Date: 2026-12-19
Capability: keeping confirmations meaningful (Z0), P18 steps 6 and 8, after M2
Supersedes: 0071 point 5, for one number only (30 seconds becomes 15). The rest of 0071 stands.
Decided by: the operator (Miguel), on M2's result, between this and leaving every threshold as it was
Change (planned): `prototypes/p18-confirmation-flow/state-seed/red-zones.json`, one test that repeats the number, and a
Red Zone list request in the real factory state that the operator confirms

## Status

Adopted for P18, provisional: it rests on two confirmations. Written before the change.

## Context

0071 point 5 raises `rubber-stamp-suspected` (a finding, never a block) when at least 3 of the last 5 confirmations were
signed less than 30 seconds after the request was opened, or when a weakening was signed in less than 10 seconds. It
calls all three numbers guesses to be set from M2.

M2 ran on 2026-12-19 (record `20261219T090157Z-m2-operator-cost.json`, clean commit `7a25689`): ten requests, three
signed, seven not.

- The three signed requests weaken nothing. From open to signature they took 123.6 s, 29.7 s and 21.6 s. The first is
  not a reading time: the operator stopped to ask a question while its clock ran.
- So the two usable confirmations, of a two-line and a one-line strengthening, both fall under 30 seconds. One more
  like them and the rule as seeded reports an operator who read every request.
- No weakening was signed. The seven refusals took 5.2 s to 29.5 s; the two fastest were requests whose headline was
  enough to refuse.
- All ten were decided in one sitting, so M2 says nothing about the 7-day expiry or the budget of 5 requests in 7 days.

## Options considered

| Option | For | Against |
|---|---|---|
| Leave 30 s | No change on two data points | The data shows it misfires on honest reading of small requests; a finding that fires on honest use is ignored |
| **15 s** | Below both honest confirmations (21.6 s, 29.7 s), above the time a one-line request can be read at all | Still a guess: two points say 30 is wrong, not that 15 is right. A stamp given after 15 s is not seen |
| Scale the limit with the size of the request | A 46-line request and a one-line request should not share a limit | No data to fit a scale to; more code in the core for a consistency check |
| Drop the signal | Nothing to tune | 0071's reason for it stands: it is the only sign of a habit forming |

## Decision

1. **`rubber_stamp.fast_s` goes from 30 to 15.** The window (5) and the count (3) stay.
2. **`rubber_stamp.weakening_min_s` stays 10, `expiry_days` stays 7, `volume` stays 5 requests in 7 days.** M2 has no
   data for any of them. They remain guesses and are named as such wherever they are reported.
3. **The change goes the way every change to the Red Zone list goes:** a request in the real factory state, confirmed
   by the operator's presence signature. The differ treats `rubber_stamp.*` as "any change weakens", so the request is
   shown as a weakening and is signed by typing its code. One signature: one eligible operator is on the list (0071
   point 3). There is no replay: no corpus case covers this list.
4. **What kind of check this is: consistency.** The finding blocks nothing and stops no attacker. It tells an honest
   operator that a habit may be forming. Lowering it lets no request through that was stopped before.

## Found while preparing this

- **`p18.cli` has no command that proposes a change to the operator list or the Red Zone list.** `request` builds
  release requests only. List requests exist in the tests and in M2, which call `apply.propose_change` themselves. This
  request is built by calling that function from a one-line command, written out in the P18 README. A command for it is
  a change to the runner: it changes the gate set, so it ships in a release request with a replay, not here.
- **Everything under `host/` is part of the release tree**, so a helper script there is a factory change too. The same
  holds for it.

## Consequences

- M2's two honest confirmations no longer count as fast.
- The first confirmation in the real factory state is this request: a weakening of the Red Zone list, signed by its
  code. M2 has no such case, so its time from open to signature is the first data point for point 2's 10 seconds.
- Until the request is applied the real state says 30 and this checkout's seed file says 15. New test and exercise
  states are seeded with 15 from then on.

## Re-evaluate when

- Twenty real confirmations are in the ledger, or the first `rubber-stamp-suspected` finding is raised, whichever comes
  first. The ledger keeps the time from open to signature for every real confirmation; the three numbers are set again
  from that data.
- A weakening is signed for real: that is the first data for the 10 seconds of point 2.
