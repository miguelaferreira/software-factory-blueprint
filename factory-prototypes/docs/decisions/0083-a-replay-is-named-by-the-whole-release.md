# 0083 A replay result is named by the whole release it ran, and a request refuses evidence for another

Date: 2026-12-20
Capability: Red Zone confirmation flow (Z1), the corpus replay, P18 review round 2, brief W1
Amends: 0081 point 7 (what names a cached replay result), 0067 point 6 and 0069 (what the verifier asks of the evidence)
Code (planned): `prototypes/p18-confirmation-flow/src/p18/{replay,verifier,codes}.py`,
`prototypes/p18-confirmation-flow/tests/{attacks,teststate,test_unit_review_round2,test_replay}.py`

## Status

Adopted for P18. Written before the code.

## Context

0081 point 7 names a cached replay result by the candidate's gate-set version, a hash of the corpus and the runtime. The
gate-set version (0035) covers a release's `store/`, its `runner/` and the host tools. It leaves out `extra/`, on
purpose: no gate result depends on `extra/`.

A replay's result does. Since 0075 a replay runs in a copy of the factory made of the whole candidate, and since 0078
`extra/` is said to be what the corpus's real cells run: the cell image recipe, the guard, the broker, the gateway. Two
candidates that differ only in `extra/` have one gate-set version, so they share one cached result. The second review
round gave the case: a weakening request whose `extra/` changes the broker is answered with the replay of an earlier
candidate with the same store and runner, and its request says "every corpus case is still stopped" about a broker that
never ran.

The verifier cannot see it. `check_request` asks that a replay result's `gate_set` equals the core's, and both
candidates have that gate set. The suite's evidence is checked the same way.

A release already has a name that covers every file: the release id (0066), the hash of the whole tree, which a store
or release request carries as `change`.

## Options considered

What names a cached result:

| Option | For | Against |
|---|---|---|
| The gate-set version, the corpus, the runtime (0081 point 7) | A candidate that changes nothing a gate reads is answered from the cache | Leaves out `extra/`, which the cells of a replay run |
| The gate-set version and a hash of `extra/` | Covers what runs | Two names where the release id is one; `images.json` and anything a release gains later are again left out |
| **The release id, the corpus, the runtime** | One name for exactly what the replay's copy was made of and checked against (0075 point 2) | A candidate that differs in a file no cell and no gate reads, such as `extra/host/README.md`, replays again: about 13 minutes per runtime |

What the verifier asks of the evidence:

| Option | For | Against |
|---|---|---|
| The result's gate set equals the core's (0069) | Built | True of a result for another `extra/` |
| **The result names the release it ran, and that is the request's `change`** | A result for another tree cannot be attached by mistake, by Z1's own cache or by hand | It is still Z1's word (gap G3): whoever holds the state writer's key writes the right id on a result that never ran |
| The verifier reruns the replay | Closes G3 | A hook cannot run cells (0069) |

## Decision

1. **A cached replay result is named by the candidate's release id, a hash of the corpus and the runtime.** The
   gate-set version no longer names it.
2. **Each replay result records the release it ran** (`release`), beside its gate set. A result with no `release` is
   malformed.
3. **`check_request` refuses a store or release request whose replay result names a release other than the request's
   `change`**, with the code `evidence-for-another-release`. The gate-set check stays, with its own code.
4. **The suite's evidence is the same:** it records `release`, and `check_request` requires it to equal `change`.
5. **A post-hoc record's results carry `release` too**, because the same functions make them. The verifier checks a
   post-hoc record's top level only, as before; that is not changed here.
6. **Corpus case 30 gets two rows** for two candidates with one store and one runner whose `extra/` differs: the
   second finds no cached result of the first; and the first's result, attached to the second's request by hand and
   pushed past Z1, is refused by the state hook. A test shows that a second request for the same tree is still
   answered from the cache.
7. **What this is:** consistency in Z1 (the cache), and a check in the verifier that stops a mistake and a lazy forgery.
   It is not security against a process with the operator's rights. Gap G3 stands.

## Consequences

- A release request that changes only `extra/` now costs a replay of its own. A change to `extra/host/README.md`
  costs one too; that was already so for the request (any byte is a weakening), and is now so for the compute.
- The shape of the evidence changes. A state that holds a request with a replay or a suite made before this no longer
  verifies (0081 point 1). The real state, seeded anew on 20 December, holds no request, so it loses nothing.
- **This change cannot reach a state through an ordinary release request.** The request that carries it has a replay
  result in the new shape, and it is judged by the verifier of the release in force, which refuses a result with a
  field it does not know (`request-malformed`). Read from the code at `0b8543f`, not run. The ways in are a new seed by
  the operator (0081 point 1) or an emergency request, which carries no replay. Neither is done here: the brief gives
  this round no operator time. Until one is, this checkout is not the release the real state has in force, and the
  real gate runner refuses to gate from it (0069 point 3), as designed.
- Replay results cached under the old name are not found again. They are left where they are.

## Re-evaluate when

A release tree gains a part that a replay does not run and that changes often (the cost in point 1's table then
matters); the verifier carries versions of the request's computation (the third consequence then goes); a referee on
the git host reruns the gates (G3).
