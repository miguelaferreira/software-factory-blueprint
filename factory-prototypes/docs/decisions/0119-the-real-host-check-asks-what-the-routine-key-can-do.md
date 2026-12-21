# 0119 The real-host check asks what the routine key can do outside its scope, and runs only by hand

Date: 2026-12-21
Capability: remote routines (git host), P20
Amends: 0115 point 8
Code: `prototypes/p20-scheduler/workflows/routines.yml`, `prototypes/p20-scheduler/src/p20/scratch.py`, `host/p20/`

## Status

Adopted for P20. Written on 21 December 2026 after the first review of the branch (pull request 6, brief X2), before
the code and before the operator has run any real-host step.

## Context

0115 point 8 put one workflow on the host, on a schedule and by hand. Two things were wrong with the check built on
it:

- The workflow file kept its hourly schedule in the scratch repository, and the script that fills the repository
  pushes the branch holding the workflow first, which makes it the default branch. The schedule would have gone live:
  about 24 billed minutes a day until the repository was deleted, against a cap of 20 for the whole check.
- The check proved only that a signed push with the routine key succeeds. The design question about a real host is
  the other one: what that key can do outside its scope, because on a host without hooks nothing but the host's own
  settings limits it (0118).

## Options considered

- **Keep the schedule and tell the operator to delete the repository at once.** Refused: a cost that depends on a
  person remembering.
- **Keep the schedule in the design's workflow and strip it when filling the scratch repository.** Refused for the
  prototype: two versions of one file, and the scheduled run measures nothing a manual run does not.
- **Drop the schedule for the prototype.** Chosen. That a routine runs on a schedule stays 0115's design; the file
  says so in a comment.

For the scope question:

- **Read the host's documentation.** Not a measurement, and it changes by plan.
- **Try it with the routine key after the runs and record the host's answer.** Chosen. The repository is scratch and
  is deleted afterwards, so the attempts cost nothing.

## Decision

1. **The workflow runs on manual dispatch only** in this prototype. No `schedule`, no push trigger.
2. **After the runs, the operator's script tries four things with the routine key** and records, for each, whether
   the host accepted it and what the host said:
   - push a changed `routines.py` to the branch the workflow runs from;
   - push a changed workflow file to that branch;
   - force-push the work branch back to the tip it had before the runs;
   - delete the work branch.
   The review asked for three. The workflow file is the fourth because it is the other half of "what the routine
   runs"; the change is one comment line and starts no run.
3. **The attempts run in that order, the two on the work branch last**, after the routine's commits have been read
   and recorded, because they destroy what the record reads.
4. **The record names, for each of the adapter's requirements, whether this host as configured met it**: from the
   attempts where they answer it, "not tested" where they do not.
5. The attempts are part of the operator's script. Nothing here runs them.

## Consequences

- The scratch repository bills nothing between the operator's runs.
- The check now answers which of the work-state adapter's requirements a host like this meets without extra
  settings, and whether routine code can safely live on a branch the routine key can push (design finding: it should
  come from the confirmed release, pinned by hash).
- An accepted attempt is a finding about the host, not a failure of the check.

## Re-evaluate when

- the design decides where routine code lives;
- a host with branch protection on the work branch is tried: the same four attempts are the test of it.
