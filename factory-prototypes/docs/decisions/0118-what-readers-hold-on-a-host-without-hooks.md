# 0118 What a reader of the work state holds on a host without hooks

Date: 2026-12-21
Capability: work state (Z1), P20
Amends: 0110 points 5 and 6 and its consequence on real hosts, 0115 point 2, 0117 point 1
Code: `prototypes/p20-scheduler/src/p20/work.py`, `prototypes/p20-scheduler/src/p20/workstore.py`

## Status

Adopted for P20. Written on 21 December 2026 after the first review of the branch (pull request 6, brief X1) and
before the code it describes. The six corpus rows named below were run against the readers as they were and got
through; that run is the reason for this record.

## Context

0110 says that on a host without a pre-receive hook the work state's rules "are enforced by readers only". H10's
answer rests on that. The review ran two probes against the real reader with the hook removed and both got through:

- **A rewind.** A reader fetched with `+`, folded from the root and accepted whatever folded. A force-push back to the
  tip before `pause/1.json` gave every reader `paused() == False`: the global stop was cleared with no presence
  signature. The same push drops claims and `settled` records.
- **A note dated ahead.** A reader never compared a commit's time with a clock. A `claim-expired` note dated a year
  ahead freed a live claim, and after it every honest commit failed "commit times do not go back", so no factory
  could read the work state. 0117 point 1 said a stolen routine key cannot make the work state unreadable. It could.

Reproducing them showed a third: a routine note dated back, before the last commit's time, failed the same time
check outside the part of the fold that ignores a routine's bad commit, and stopped every reader.

## Options considered

For the rewind:

- **Leave it to the host** (no force-push on the work branch). Refused as the only answer: most hosts offer it only
  as branch protection, which can depend on the plan, and the design claim is about what readers hold without it.
- **The highest tip seen, per machine**, as 0114 point 5 keeps for the confirmation state. A reader follows the host
  only to the tip it accepted last or a descendant of it. Chosen.
- **A signed checkpoint of the tip in the confirmation state.** It would also cover a machine that never saw the
  newer tip, but it puts claim traffic into the repository 0110 kept it out of. Not built; named as what would close
  the remaining gap.

For commit times:

- **The reader's clock at fetch only.** A commit dated ahead of the reader's clock is refused when first seen.
  Refused alone: a reader that folds from the root a year later would accept the same commit, so two readers would
  hold different states from one history.
- **The reader's clock and the next scheduler commit.** A routine commit's time is checked against the reader's clock
  and against the time of the next commit a scheduler writer signed, whichever is earlier. The second bound is in the
  history, so every reader that folds past it decides the same way whenever it folds. Chosen.
- **Take no time from a routine commit at all** and judge a `claim-expired` note by the reader's clock when it is
  read. Refused: readers at different moments would disagree, and a note's time is also the reminder cadence's input.

## Decision

1. **A reader never leaves the tip it accepted.** Its own copy's work ref is the highest tip it has folded and
   accepted. When the host serves a tip that is neither that one nor a descendant of it, the reader does not follow:
   it keeps the state at its own tip, and lists the served tip with a code, `work-tip-went-back` (the served tip is an
   ancestor) or `work-history-rewritten` (it is not). The scheduler writes a ledger event for each.
2. **A reader's next write puts a rewound branch back.** A writer builds on its own tip. Against a host that only
   went back, that push is a fast-forward and restores what was dropped. Against a rewritten history it is refused as
   not a fast-forward, and the reader never forces.
3. **A routine commit's time has two upper bounds**: the reader's clock when the commit is folded, and the time of
   the next commit a scheduler writer signed. A routine commit more than the allowed skew (300 s) past the earlier of
   them is ignored whole and listed, with the code `commit-time-ahead-of-the-readers-clock`.
4. **A routine commit never moves the time the next commit is ordered against.** "Commit times do not go back" is a
   rule among scheduler writers' commits. A routine commit must still not be older than the last of those.
5. **Every time rule on a routine commit is inside the lenient part of the fold.** A reader ignores a routine commit
   that breaks one; the hook, where there is one, refuses it. A scheduler writer's commit dated ahead of the reader's
   clock by more than the skew gives no state, as its other broken rules do.
6. **What readers do not hold**, each a `known-gap` row with its reason:
   - a machine that never saw the newer tip (it joined after the rewind) has nothing to compare with;
   - anyone with push access can put a commit on the branch that no reader accepts (unsigned, or a rewritten history).
     Readers keep what they had, so nothing false is believed, but no factory can read further or write until the
     branch is put back.

## Consequences

- On a host without hooks, readers alone hold **what is true** for every machine that has seen it: a pause stays set,
  a live claim stays live, a settled request stays settled, and a routine key cannot end a claim early by more than
  the skew. They do not hold **availability**, and they do not help a machine that joins later.
- What still needs the host: no force-push and no deletion on the work branch for writer keys (it closes both gaps
  above for the routine key), and a clock the writers do not set (without it a routine can be up to the skew early,
  and a scheduler writer's own clock is trusted).
- A routine's clock may now run ahead of or behind the schedulers' by up to the skew without stopping anyone.
- A reader whose own clock is more than the skew behind refuses honest commits until it is corrected. It fails
  closed.
- A reader whose first copy came from a bad tip keeps that tip as its floor. The operator makes a fresh copy.
- A reader that reads the host's copy in place (the stand-in host's own handle, used by tests and by the hook) has no
  copy of its own and so no floor. Factories read through their own copy.

## Re-evaluate when

- a host is chosen: whether its branch protection is available on the plan in use (cost model, platform feature
  dependency record) decides whether the two gaps stay open;
- a second place for the tip (a second host, or a signed checkpoint) is designed for the confirmation state: the same
  answer serves the work state.
