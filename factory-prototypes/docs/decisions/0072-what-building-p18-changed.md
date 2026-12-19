# 0072 What building P18 changed in 0064 to 0071

Date: 2026-12-18
Capability: Red Zone confirmation flow (Z1), P18 steps 1 to 9
Amends: 0064 (the seed), 0066 (the evidence's shape), 0067 point 6 (replay failures), 0068 point 2, 0069 (what the start
check reads); the brief's M2 (where it runs)
Code: `prototypes/p18-confirmation-flow/src/p18/{replay,m2,state,seed,codes,sanitize}.py`,
`prototypes/p14-gate-core/src/p14/store.py`, `prototypes/p14-gate-core/tests/remote_attacks.py`

## Status

Adopted for P18. Written after the code, from what building and running it showed.

## Context

0064 to 0071 were written before the code. Building found places where they were wrong, silent, or where the brief's
wording could not be followed as written. A committed record is never edited, so they are collected here.

## Options considered

| Point | Options | Verdict |
|---|---|---|
| A corpus test whose set-up fails during a replay | Count it as a case that gets through (fails safe for the operator) | It buried the signal: 213 "cases" in ten seconds, and the result was cached |
| | **Count it as not replayed; never cache a replay with set-up errors** | Chosen |
| Where M2 runs | In the real state repository, as the brief says | Three of its ten requests weaken the gates; a measurement must not weaken the factory |
| | **In exercise state repositories, one per request, seeded with the operator's real key** | Chosen |
| What the start check hashes | The files of the checkout | Kept, with what it costs said plainly (point 5) |
| | An installed copy of the release's code | Right, and not built: Z1 has no installer for itself yet |

## Decision

1. **A replay failure is not a finding.** A corpus test that ends in a set-up error (no runtime, a cell that did not
   start, another suite holding the control plane) is listed as not replayed. The evidence gains an `errors` count,
   the request says "could not be set up", and a replay with errors or cut by the cap is not cached. Found when a dry
   run of M2 started replays beside a running suite.
2. **Only Z1's request builder and `make p18-m2-prepare` start a replay.** The operator's M2 run and every dry run read
   prepared replays, and stop with a message when there is none.
3. **M2 runs in exercise state repositories** under `.factory/p18/m2`, one per request, each seeded by the same code as
   the real seed with the operator's real key. The signatures and the touches are real. The state is not the
   factory's, so a confirmed weakening weakens nothing, and every candidate's gate set is known in advance, which is
   what lets the replays be prepared. The real state repository is still seeded by the operator (`make p18-seed`).
4. **One confirmation per operator and request, by layout** (`confirmations/<request>/<operator>.json`). A second key
   of the same operator has nowhere to put a second record, so "two keys of one operator count once" holds before the
   verifier counts, and the verifier counts per operator as well.
5. **The start check reads the checkout, so editing the runner stops the gates.** Seen during this build: runner files
   were edited while the container corpus ran, and every gate run after the edit gave `gate-set-not-confirmed`. That is
   the check working, and it shows what 0069 left for later: Z1 should run from an installed release tree. Until it
   does, a factory checkout must not be edited while it gates, and a rollback across a code change stops the gates
   until the checkout is moved (0070 point 6).
6. **A seed may carry `seed.json`**, naming the tip it supersedes and a note. It is how the key-loss procedure's new
   seed says what it replaces. It is allowed only in a seed.
7. **Only one request of a kind is open at a time, enforced by the state hook** (`another-request-open`): 0068 point 2
   said it; the walk checks it when a request is committed.
8. **Every refusal has a code** (`codes.py`), the hooks' ref-level refusals included, and corpus cases name codes.
9. **`request.txt` wraps at spaces** where it can. It is read by a person.
10. **`GateStore.install` (copy a folder) stays** for host-only tests of the store's own rules. Nothing behind a
    protected remote uses it: sessions, the corpus, M1 of P15 and the CLI install from a release in a state repository.
11. **The remote hook checks the gate set last**, so every earlier refusal keeps its reason. P14's scripted pushers
    (case 10) now name the confirmed gate set in their forged merges, so each is still refused for what its name says.

## Consequences

- The evidence's shape changed after 0066 was written (`errors`). The verifier checks the shape, so a request built by
  older code would not verify; there is none.
- M2 measures the operator's time on real requests with real touches, not the effect of applying them to the real
  factory. The first real confirmations will be the first requests after the real seed.
- Point 5 is a limit of the prototype that an operator will meet: a `git pull` on the factory checkout stops the gates
  until a release with that code is confirmed. That is 0035's cost with a signature attached, and it argues for the
  release train: code changes arrive as confirmed releases, not as pulls.

## Re-evaluate when

Z1 runs from an installed release (point 5 then goes); the first real two-operator factory (point 3's exercise states
cannot show a second person reading the same request).
