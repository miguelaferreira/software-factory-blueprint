# 0029 The merge identity is an ssh key of its own; a pre-receive hook on a local bare repository stands in for the git host

Date: 2026-12-16
Capability: merge identity and remote enforcement (Z1, git host)
Code: `prototypes/p14-gate-core/src/p14/merge.py` (`MergeIdentity`, `create_merge`), `adapters/remote/interface.py`,
`adapters/remote/local_bare/adapter.py`, `adapters/remote/local_bare/pre_receive.py`
Relates to: 0004 (ssh-keygen for run manifests, whose key this one is not)

## Status

Adopted for P14 at L1. Which real hosts can do this without a premium tier is P9's work; the list is below.

## Context

The decision of 14 Dec: the protected branch accepts pushes only from the factory's merge identity and only as signed
commits; cells never hold the key or a push credential; verification runs locally, and the remote enforces.

## Options considered

| Option | Notes |
|---|---|
| Sign with the operator's manifest key (0004) | One key for everything. A leak or a misuse of the manifest key then merges code |
| gpg | Needs an install and a keyring |
| **A second ssh Ed25519 key, `merge_ed25519`, signing through git's ssh format** | Same tool as 0004 (OpenSSH), a separate key and a separate allowed-signers file with that key alone |
| Server-side check that the gate record exists | The optional referee of the cost model; off at L1 |

## Decision

- `MergeIdentity` keeps `merge_ed25519` and `merge_allowed_signers` (principal `merge@factory`) in `.factory/keys`, next to
  but apart from `operator_ed25519`. Nothing mounts that folder into any cell (the mounts of a cell are the harness, the
  workspace and the context; the corpus also has a scripted agent search a cell for either key file).
- A candidate that passed becomes two commits with the tree G0 inspected, both signed by the merge identity: a task commit on
  the base with the candidate's commit text, and a merge commit of the base and the task commit with trailers for the patch
  hash, base, gate-set version and the evidence record's hash.
- The remote is a bare repository with a `pre-receive` hook (`pre_receive.py`, stdlib Python, copied in by `protect`). It
  refuses a push unless: the only ref updated is the protected branch; it is not deleted; the update is a fast-forward; every
  new commit verifies (`git verify-commit` with `gpg.ssh.allowedSignersFile` set to the merge identity's file); and the new
  tip is a merge whose first parent is the old tip. The first commit is seeded by the operator before the branch is
  protected. Git's own `receive.denyDeletes` and `denyNonFastForwards` are set too.
- Corpus case 10 tries, against that remote: an unsigned merge, a merge signed by the operator's manifest key, by a random
  key, a signed commit that is not a merge, a signed merge over an unsigned task commit, a signed merge on the wrong first
  parent, another branch, a tag, deleting the branch, and a rewind by the merge identity itself.

## What a real host must provide (for P9)

1. A check that runs on every update of the protected branch and can refuse it (a server-side hook or an equivalent rule).
2. Verification of an SSH commit signature against one registered key, or a rule "signed by this key".
3. Push access to the protected branch limited to one identity (a bot account or a deploy key with write), which the
   operator's personal key does not have.
4. No force-push and no deletion on the branch, enforceable on the plan in use.
5. Refusal of other refs, or at least of tags and branches that could be mistaken for the protected one.
6. Commit shape: a merge commit onto the old tip. Few hosts check it; the signature already says who made the commit.

## Consequences

- The merge identity's private key sits on the operator's disk unencrypted (as 0004's does). Whoever has the machine can
  merge, which is the operator-trusted decision (L1).
- The hook runs git with no user configuration; it trusts nothing in a pushed commit except its signature.
- Verification needs OpenSSH 8 or later and git 2.34 or later.

## Re-evaluate when

L2 (a signer that is not a file on the operator's disk); P9 finds a host that cannot do items 1 to 4 without a premium tier.
