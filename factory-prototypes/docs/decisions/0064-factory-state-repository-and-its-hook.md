# 0064 The factory state repository is an append-only bare repository; every reader verifies its history from a pinned seed

Date: 2026-12-18
Capability: factory state (Z0 records, written by Z1), P18 step 1
Code (planned): `prototypes/p18-confirmation-flow/src/p18/state.py`, `adapters/state/interface.py`,
`adapters/state/local_bare/adapter.py`, `adapters/state/local_bare/pre_receive.py`
Relates to: 0029 (the protected remote and its hook, whose shape this follows), 0030 (the gate store this replaces as
the place a gate set comes from)

## Status

Adopted for P18. Written before the code.

## Context

Today whoever runs `make` changes the gates (0030). P18 needs one place that says which gate store, which factory
release and which operators are in force, and that changes only by a confirmed request. The gates doc puts it in "the
factory state repository" and says any git client must be able to read a request there.

The attacker to design against has the operator's user rights on the operator's machine (a process that escaped a
cell). It can read and write every local file, including the state writer's key and a local bare repository's refs and
hooks. So a rule that only the local hook enforces is consistency. What such a process cannot do is produce an operator's
presence signature (0065). The design therefore has to make every reader depend on those signatures and on nothing else
that is local.

## Options considered

| Option | Verdict |
|---|---|
| A directory in `.factory/` with read-only modes (0030, today) | A user-rights process changes the modes. No history, no signatures |
| A branch of the factory repository | Ties state to whoever can push the factory repository, and to its history rewrites |
| A hash-chained JSON-lines file like the ledger (0007) | Append-only by convention only, and no git client renders it, which the gates doc asks for |
| A bare repository whose hook checks structure only (fast-forward, signed by the state writer) | The state writer's key is a file on disk. An escaped process signs as the state writer and moves the pointer |
| **A bare repository whose hook checks structure and runs the confirmation verifier on every change of effect, and whose readers re-verify the whole history from a pinned seed commit** | Chosen |

## Decision

1. **Layout.** One branch, `refs/heads/state`. Top level:
   - `operators.json` and `red-zones.json` (the lists in force; 0065, 0071);
   - `active.json`: the active release, and the record that justifies it (`seed`, a confirmation's request, or a rollback);
   - `releases/<change-hash>/`: the full tree of a candidate release (gate store bytes, runner and adapter code, harnesses,
     image recipes and locks, `host-tools.json`, `images.json`). A tree is a release only once `active.json` has named it;
   - `requests/<request-hash>/request.json`, `request.txt`, and `change/` for a change that is not a release tree;
   - `confirmations/<request-hash>/<operator>.json`, `rejections/<request-hash>.json`, `applied/<request-hash>.json`;
   - `revocations/<release>.json`, `rollbacks/<sequence>.json`, `posthoc/<request-hash>.json` (0071's emergency runs).
2. **One writer.** Z1 writes through a state-writer identity: `state_writer_ed25519` in `.factory/keys`, a key of its
   own (not 0004's manifest key, not 0029's merge key, not an operator key). Every commit is signed by it and has one
   parent. No cell mounts the repository or that folder, and no cell holds a credential for it.
3. **The hook (`pre_receive.py`, stdlib, copied in with the verifier's modules by `protect`).** It refuses the push unless:
   - the only ref is `refs/heads/state`, it exists already (the seed is put there before protection), it is not deleted
     and the update is a fast-forward;
   - every new commit is signed by the state writer, has exactly one parent, and its committer time is within five
     minutes (a guess) of the host's clock;
   - every path under the record folders is added, never modified, deleted or renamed, and no path outside the layout
     appears;
   - a new confirmation record verifies (0069) at the commit that adds it;
   - `operators.json`, `red-zones.json` and `active.json` change, and `applied/` and `revocations/` grow, only in a commit
     that the verifier accepts as the apply of one confirmed request or as one rollback (0069, 0070), and the change is
     exactly what that request or rollback says.
4. **Readers trust the seed, not the tip.** Each reader (the gate runner, the protected remote's hook, the apply step)
   holds the seed commit's hash and the state writer's public key, and walks the history from the seed, re-running the
   same checks as point 3 on every commit. A tip that does not descend from the seed, or holds one commit that fails,
   gives no state at all. Verified prefixes are cached by commit hash; the cache saves time and decides nothing.
5. **The seed.** The operator makes the first commit by hand (script in `host/p18/`): the operator list, the Red Zone
   list, and the release in force that day, justified as `seed`. Its hash is what readers pin. The operator writes it
   down outside the machine.
6. **The control state has a digest.** `base` in every request is SHA-256 over the active release, the hashes of the
   two lists and the set of revocations. Any apply or rollback changes it, so every other open request goes stale.

## What a real host must provide (for P9)

1. A check that runs on every update of the state branch, can refuse it, and can run a program: the verifier needs the
   old and new trees and `ssh-keygen` 8.2 or later (security-key signatures). Hosted services without custom
   pre-receive hooks cannot do this; a required status check runs after the push and is not the same thing.
2. Push access to the state branch for the state-writer identity only. Cells, the merge identity and the operator's
   personal key have none.
3. No force-push, no deletion, and no other ref (or other refs that nothing reads).
4. Verification of an SSH commit signature against one registered key.
5. The hook's own configuration (the state writer's key, the verifier's code) changeable only by the host's
   administrator, who is the operator, with a credential Z1 does not hold.
6. Read access for the product remote's check (0069): the same host, or a fetch it can make.
7. A clock the state writer does not set.

## Consequences

- What is security: a state change of effect needs operator presence signatures that verify from the seed, at every
  reader. What is consistency: the state writer's signature, the local hook, the local pin of the seed, the cache.
- On the local stand-in a user-rights process can replace the bare repository, its hook and the pinned seed together.
  Nothing local stops that. A real host under point 5 does; so does the seed hash on paper, if someone compares it.
- Release trees are stored whole. Git stores an unchanged file once, so a release that changes three files adds three
  blobs. In return any reader can recompute a request from the two trees without the factory checkout.
- The history grows for ever. That is the point of it; M4 measures what verification from the seed costs.

## Re-evaluate when

P9 picks a host (its hooks decide what of point 3 survives); verification from the seed is too slow without the cache;
several factories share one state repository.
