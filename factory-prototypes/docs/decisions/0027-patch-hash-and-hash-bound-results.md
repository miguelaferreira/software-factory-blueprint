# 0027 The patch hash: exact bytes of the patch and the commit text, nothing canonicalised

Date: 2026-12-16
Capability: hash-bound gate results (Z1)
Code: `prototypes/p14-gate-core/src/p14/results.py` (`patch_hash`, `Keys`, `Candidate`), `pipeline.py`

## Status

Adopted for P14.

## Context

The gates doc binds each result to (patch hash, base commit, gate-set version) so that an edit after green, a rebase and
a gate-set upgrade each invalidate earlier results. The patch hash has to be defined well enough that an edited patch
cannot keep it, and that is mostly a question of what is not normalised.

## Options considered

| Option | Edited patch keeps the hash? | Notes |
|---|---|---|
| Hash the patch bytes as the cell wrote them | No | Simplest. The commit text, which ends up in history, is outside it |
| Hash a canonical form (strip trailing whitespace, sort files, normalise line endings, drop `index` lines) | Only if the canonicaliser is right | A normaliser is code an attacker reads: whatever it forgets is a free edit, and it must agree with git on what "the same patch" means |
| Hash the resulting tree | No, but a different patch can give the same tree | The tree is what is merged; but the commit text, and how the change got there, are not in it |
| **The exact bytes of the patch and of the commit text, each framed by label and length** | No | The text is bound too. Different spelling of the same change is a different candidate, gated again |

## Decision

```
patch_hash = SHA-256( "factory-candidate-v1\n"
                      "patch <n>\n" <patch bytes> "\n"
                      "message <m>\n" <commit text bytes> "\n" )
```

- **Canonicalised:** nothing. Not line endings, trailing whitespace, header order, file order, modes or `index` lines. The
  commit text is taken as bytes (it must be UTF-8, which G0 checks).
- **Why an edited patch cannot keep the hash:** every byte of both inputs is in the preimage, the length prefixes make the
  split between patch and text unambiguous (no byte moved from one to the other leaves the preimage unchanged), and
  SHA-256 is collision resistant. A semantically equal rewording is simply another candidate: it costs a gate run, which is
  the safe side.
- **Read once:** the factory reads the cell's `patch.diff` and `message.txt` once from the hand-off copy, capped at 1 MiB,
  into a `Candidate` of bytes. Every gate and the merge use those bytes; nothing re-reads the file the cell wrote.
- **Bound again at the end:** the merge recomputes the keys from the bytes it holds, applies the patch to the base again,
  and refuses unless the tree equals the one G0 inspected (0028).
- The base is the commit hash, the second key. The third key is the gate-set version (0030).

## Consequences

- A rebase changes the base key even when the patch bytes are unchanged, and the old results stop counting (tested: the
  rebased candidate is refused on `G0:base`, then merges after being gated again).
- Whoever can alter the stored bytes between gating and merging changes the hash and is refused. The corpus tests four
  such edits: an appended hunk, one changed byte, one word added to the commit text, a swapped patch.
- The hash says nothing about who wrote the patch. The agent is still untrusted; the hash only stops the edit.

## Re-evaluate when

Reviewers or tooling need to recognise "the same change" across rebases (a patch-id style hash could be added as a separate
field, never as the key); the candidate becomes a git object instead of a file.
