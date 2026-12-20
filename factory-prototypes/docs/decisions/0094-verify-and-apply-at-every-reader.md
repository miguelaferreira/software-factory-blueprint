# 0094 One verifier, run at apply, before every gate run and in both hooks; what each of those stops

Date: 2026-12-18
Capability: confirmation verifier and enforcement (Z1, git hosts), P18 step 6
Code (planned): `prototypes/p18-confirmation-flow/src/p18/{verifier,apply,active}.py`,
`prototypes/p14-gate-core/src/p14/{store,pipeline,session}.py`, `adapters/remote/local_bare/{adapter,pre_receive}.py`,
`adapters/remote/interface.py`, `Makefile`
Changes in place: 0030's install (`make` copied the prototype's store) and 0029's hook (it now also reads the state)
Relates to: 0089 to 0093, 0095

## Status

Adopted for P18. Written before the code.

## Context

A confirmation that is checked in one place protects that place. The gate store is read by the gate runner, by gate
cells (mounted), by the test command's configuration and by anyone who runs `make`. A merge is accepted by the remote.

## Ways to change the gates, or release, without a confirmation

| # | Way | Stopped by |
|---|---|---|
| 1 | Edit the installed store (change the modes, write a file), then gate and merge (corpus 22) | The runner's start check: the installed store and its code no longer hash to the active release. No result |
| 2 | Run `make` with an edited source store | `make` no longer installs; it builds a request. The session installs from the active release only |
| 3 | Edit the store and the runner's check together, gate, and push a merge whose trailer names the old gate set | **Not stopped locally.** The remote sees a signed merge with a confirmed gate-set version. Gap G1 below |
| 4 | Push a merge gated under an unconfirmed gate set, honestly labelled (corpus 31) | The remote's hook: the trailer's gate set is not the active release's |
| 5 | Forge a confirmation (corpus 23) | The verifier: key type, list, flags, namespace |
| 6 | Reuse one (corpus 24): another request, a moved base, expiry, a second apply, an edit, swapped bytes, a second encoding | The verifier: recomputed request, `base`, expiry, `applied/`, canonical bytes; apply installs by hash |
| 7 | Commit an `active.json` that names a release directly (corpus 28, 29) | The state hook, and every reader's walk from the seed |
| 8 | Point the runner at another state repository (a test one, or one the process made) | The runner takes its state from the remote it will push to; the remote pins the seed. Locally: consistency, gap G2 |
| 9 | Replace the remote's hook or its pinned seed | Nothing local. A real host under 0089 point 5 |
| 10 | Supply the request, the replay result or the categories (corpus 30) | Z1 builds all three; the verifier recomputes the core. The replay result is evidence: gap G3 |
| 11 | Change what a gate cell mounts as the store after the check | The check and the mount use the same directory in one run; a write between them is a race a user-rights process wins. Gap G1 again |

## Decision

1. **The verifier** (`verifier.py`, stdlib, no import outside P18's core, so both hooks can carry a copy) answers one
   question about one request at one state commit: may it be applied? It checks, in this order and reporting the first
   failure by code:
   - the request file is canonical and sits under its own hash (0091);
   - the core recomputed from the base's control state and the change equals the request's core;
   - the envelope is well-formed and the request has not expired (against the caller's clock and the commit's);
   - `base` is the control state's digest at that commit, and no `applied/` or `rejections/` record exists for it;
   - each confirmation: its message names this request, change, base, expiry and mode; its key is listed for that
     operator, active, of an accepted type, at the base; the operator holds every category the request touches; the
     signature verifies in the namespace; presence and, where required, verification flags are set; the counter rule
     holds (0090);
   - confirmations are counted per operator, so two keys of one operator count once, and the count reaches the core's
     required number;
   - for a weakening request in `normal` mode, the evidence holds a replay for the candidate's gate-set version.
2. **Apply** (`apply.py`) runs the verifier, then writes one commit: the new `active.json` (or list, or revocation), the
   `applied/` record naming the request and its confirmations, and nothing else. The state hook runs the verifier again
   on that commit. Then Z1 installs the gate store from `releases/<id>/store/` of the state repository, checking every
   file against the release tree, and writes the ledger. The prototype's `gate-store/` folder is only ever a
   proposal's source.
3. **Before every gate run** (`evaluate` and `integrate`) the runner asks `active.py` for the active release: it walks
   the state from the pinned seed (cached by tip), and compares the release's gate-set version with the one computed
   from the installed store, the runner's code and the host tools (0035). If they differ, or the state does not verify,
   every gate gives no result (`gate-set-not-confirmed`) and nothing merges. A `GateEnv` cannot be built without a
   state; there is no default that skips the check.
4. **The protected remote's hook** (0029, changed in place) also requires that the merge commit's `Factory-Gate-Set`
   trailer equals the gate-set version of the release that is active in the state repository it is configured with
   (`factory.stateRepository`, `factory.stateSeed`, `factory.stateSigners`). It walks and verifies the state itself,
   signatures included, with its own copy of the verifier.
5. **Tests.** P14's and P15's suites build a test state repository per session, seeded with test operators (0090
   point 8) and the tree under test, and protect each case's remote with that seed. There is no flag: the same hook and
   verifier run. A real gate run cannot use that state because the runner reads the state's location and seed from the
   remote it pushes to, and the real remote pins the real seed.

## What each layer stops, and does not

| Layer | Stops | Does not stop |
|---|---|---|
| Presence signature (security) | A confirmation made by any software alone | One mistaken touch (0093) |
| Verifier at apply (security, given the seed) | Forged, reused, edited, expired, re-encoded, under-signed confirmations | Evidence that lies (G3) |
| State hook on a real host (security) | History rewrites, deleted records, pointer moves without a confirmation | On the local stand-in: nothing a user-rights process cannot replace |
| Runner start check (consistency) | Accidents, `make` with an edited store, an agent-reachable edit of the installed store | A process that edits the runner (G1) |
| Remote hook on a real host (security for what it sees) | A merge labelled with an unconfirmed gate set; a state it does not accept | A merge that lies about the gate set that ran (G1) |

- **G1: the runner can be edited to lie.** A user-rights process gates with any store, signs with the merge key (0029:
  a file on disk) and writes the confirmed gate-set version in the trailer. Only a referee that reruns the gates on the
  git host closes this (L2). P18 does not.
- **G2: local pins are local.** The seed hash in the remote's configuration and the remote's hook are files.
- **G3: the replay result and the suite result are Z1's word.** The hook cannot rerun cells. Apply compares them with
  the replay cache and the ledger, which are also local.

## Options considered

| Option | Verdict |
|---|---|
| Verify at apply only | The store can change afterwards; the remote would accept any signed merge |
| The runner check only | Row 4: nothing outside the operator's machine would know |
| A signed "release token" file the runner reads | A second artefact to keep in step with the state; the state is already signed |
| **One verifier, four callers** | Chosen |

## Consequences

- Every gate run pays a state walk (cached) and a hash of the store and code (M4).
- P14's and P15's sessions change in place: no direct install, a state per session. Their corpora must pass unchanged.
- A Z1 upgrade of git or Python changes the gate-set version (0035), so gates give no result until a release with the
  new host tools is confirmed. That is 0035's cost, now with a signature attached.

## Re-evaluate when

A remote referee exists (G1); Z1's own code runs from an installed release tree, not from a checkout.
