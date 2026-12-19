# 0079 An emergency skips the replay and keeps both signatures; a second operator confirms from their own checkout

Date: 2026-12-19
Capability: keeping confirmations meaningful (Z0) and the factory state repository (Z1), P18 review round 1, finding V5
Amends: 0071 point 7 (what the emergency bypass skips), 0064 point 2 (one writer)
Decided by: the operator (Miguel), 19 December 2026, as written in the review: keep the two-operator sign-off, also at
L1, with no automatic rollback
Code (planned): `prototypes/p18-confirmation-flow/src/p18/{request,policy,state,rules,verifier,gitread}.py`,
`adapters/state/local_bare/adapter.py`, `prototypes/p18-confirmation-flow/tests/{attacks,test_unit_flow}.py`

## Status

Adopted for P18. Written before the code. Point 4 is a proposal carried out here; its part on a real git host is not
built.

## Context

0071 point 7 built the bypass as the brief asked: one presence signature, no replay, no second signature. With two
operators on the list, either one can weaken a gate store or a release alone by calling it an emergency. The review
probed it: a lowered mutation threshold in emergency mode needs one signature with alice and bob listed.

The operator decided that two operators sign also in an emergency. At L1 the second operator runs their own factory:
they see a request when they pull the shared factory state from the git host, and confirm or reject it from their own
checkout. That meets 0064 point 2, which gives the state one writer: one key in one checkout's `.factory/keys`, and a
hook that accepts commits signed by that key only. A confirmation committed by the second operator's Z1 is signed by
another key, and the hook refuses it with `commit-not-signed-by-the-state-writer`. So the one-writer rule does not hold
once two operators work from two checkouts.

## Options considered

For the second writer:

| Option | For | Against |
|---|---|---|
| **Each operator's entry in the operator list names their Z1's state-writer keys** | The list of writers changes by an operator-list request: two-person, shown, in the history; a writer belongs to an operator | The operator list gains a field; a reader builds its signers from the state it is verifying |
| A second line in the hook's signers file, put there by the host's administrator | No change to the lists | A writer appears with no request and no record; every reader's pin must be edited by hand to match |
| Both checkouts share one writer key | Nothing to build | A private key copied between machines; no way to say whose Z1 wrote a commit |

## Decision

1. **Emergency mode skips the replay and nothing else.** The number of signatures comes from the same rule as a normal
   request (0076 point 3 included). The banner reads "EMERGENCY: the corpus was not replayed". It stays refused for the
   two lists.
2. **A request waits for the second signature with nothing rolled back** and nothing applied.
3. **The second operator confirms from another checkout.** Their Z1 fetches the state, verifies it from the same pinned
   seed, shows the request, records the signature and pushes one commit. The first checkout fetches and applies.
4. **State-writer keys are listed in the operator list.** An operator's entry may carry `state_writers`: the public
   keys (`ssh-ed25519`) of that operator's Z1. A commit after the seed must be signed by the writer the reader pinned
   at the seed, or by a writer key listed in the operator list in force at the commit's parent. Adding one is an
   operator-list request, shown as a weakening, and needs what that category needs. The field is optional, so the
   lists already seeded stay valid.
5. **What a writer's signature is worth does not change:** consistency (0064). What gives a change effect is the
   operators' presence signatures.
6. **Corpus case 26 gets two rows:** an emergency request with one of two signatures is refused at apply; with both it
   applies. A test runs the flow across two clones of one state repository with two writer keys.

## Consequences

- With two operators, an emergency is as slow as the second operator. With one operator nothing changes.
- **Not built, and missing:** a way for the factory to tell an operator that a request is waiting for them, and to ask
  them something. That is the scheduler's "awaiting confirmation" state (P20). Until then the second operator finds a
  request by fetching the state and listing the open ones.
- A real git host must verify a commit signature against a set of keys that the state itself names, not against one
  registered key (0064 requirement 4). Whether a host's branch protection can do that is for P9.
- The hook now reads writer keys from what it verifies. A commit that lists a new writer cannot use that writer for
  itself: the list in force is the parent's.

## Re-evaluate when

- P20 builds the awaiting-confirmation state.
- P9 chooses a git host: if it can only check one registered key, writers need another home.
