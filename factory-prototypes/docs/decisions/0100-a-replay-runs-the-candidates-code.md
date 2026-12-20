# 0100 A corpus replay runs the candidate's code, from a copy of the factory made of the candidate

Date: 2026-12-19
Capability: corpus replay as evidence for a weakening (Z1), P18 review round 1, finding V1
Amends: 0092 point 6 (what a replay runs). 0097 points 1 and 2 stand.
Code (planned): `prototypes/p18-confirmation-flow/src/p18/{replay,build}.py`, `prototypes/p14-gate-core/src/p14/session.py`,
`prototypes/p18-confirmation-flow/tests/{attacks,test_replay}.py`

## Status

Adopted for P18. Written before the code.

## Context

0092 point 6 says the corpus is run "with the candidate release tree in force". The review found what that meant in the
code. `replay.run` starts pytest in the checkout. The candidate reaches P14's and P15's sessions as the gate store and as
the files the gate-set version is hashed from. Every module that runs, the gate image, the in-cell runner and the
harness are the checkout's. P18's own corpus builds its tree from the checkout and ignores the candidate. `replay.suite`
runs the checkout's tests with no candidate at all. The evidence is still labelled with the candidate's gate-set version
and cached under it.

A request built by `make p18-request` from an unchanged checkout is not affected: checkout and candidate are the same
bytes. A request built in memory is, and so is one whose checkout changes during the twelve minutes a replay takes. M2's
"a comment in the runner" was built in memory: the candidate's `g0.py` was never imported, and its "0 cases" said
nothing about it. The same holds for M3's row for that request.

## Options considered

| Option | For | Against |
|---|---|---|
| **Run from a copy of the factory with the candidate written over it** | The code, the images and the harness that run are the candidate's; one rule for every kind of request | A copy per replay; an image build when a recipe changes; caches under `.factory` must be shared or rebuilt |
| Refuse to build evidence unless the checkout's `runner/` and `extra/` hash to the candidate's, before and after | Small; no copy | A request built in memory can never carry evidence, and P19's analyst builds its proposals that way; "refused" is not evidence about the candidate |
| Keep it, and label the evidence "store only" | No change | A release request that changes code would show "0 cases" about code that never ran: the mistake M2 made |

The second option was allowed by the review "if building from the candidate is too slow". It is not slow: the copy is a
few megabytes, and both images are already tagged by the hash of their inputs, so an unchanged recipe builds nothing.

## Decision

1. **A replay runs in a copy.** `replay.run` copies the factory folder (without `.git`, `.venv`, `.factory` and the
   measurement records) into the replay's temporary folder. It removes from the copy every file that a release tree
   would hold (`store/`, `runner/`, `extra/`) and writes the candidate's files in their place. pytest runs there, with
   the copy as working directory and Python path, by the interpreter that runs the replay.
2. **The copy is checked to be the candidate.** Before pytest starts, the tree built from the copy must be the
   candidate tree, file for file. After pytest ends it is built again. Evidence is produced only if both are equal;
   otherwise the replay fails with `replay-tree-not-the-candidate`. Both hashes are the candidate's release id, so
   nothing new is added to the evidence's shape.
3. **Images come from the candidate.** The cell image and the gate image are tagged by the hash of their recipe and
   inputs, read from the copy. A candidate that changes a recipe builds its image inside the replay, within the cap.
4. **Caches that are named by the hash of what they hold are shared with the checkout**, by a link in the copy's
   `.factory`: the dependency environments (0044, keyed by lock and builder inputs). Keys and test state are not shared.
5. **`FACTORY_REPLAY_TREE` goes.** In the copy, the tree under test is the copy's own, for P14's, P15's and P18's
   corpus alike. One path instead of two.
6. **`replay.suite` runs in the same kind of copy.**
7. **The tests of the corpus are the checkout's.** A candidate cannot change the corpus it is measured by; the corpus is
   not part of a release tree. A candidate that adds a corpus case is measured by the corpus that was there before.
8. **Corpus case 30 gets the row `evidence-from-other-code`:** a candidate whose `g0.py` admits an edited protected
   test, proposed as "comment only". The replay must list case 1.

## Consequences

- A replay costs a copy and, for a candidate that changes an image recipe, an image build. M3 is measured again for one
  code-change request.
- Evidence already in M2's exercise states for "a comment in the runner" is evidence about the checkout. It was refused
  by the operator and is not applied anywhere.
- The replay result stays Z1's word (gap G3): a process with the operator's rights can still write one.

## Re-evaluate when

- A replay with an image build passes the 15-minute cap.
- The corpus becomes part of a release tree.
