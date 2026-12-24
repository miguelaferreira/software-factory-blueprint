# 0167 P2: real workers: an agent in the cell, the gates after it, and order between tasks

Date: 2026-12-22
Capability: scheduler, workers
Slug: `p2-real-workers-behind-the-scheduler`
Builds on: 0109 and 0111 (scheduler), 0028 (merge), 0013 (hand-off)

## Status

Adopted for P2. Written before the code.

## Context

P20's workers run a scripted agent, and their gate phase is a timer that always passes. Its tasks have no order, and a
rejected task goes back with nothing but a count.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Where the gates run | In the scheduler's loop | A gate run takes minutes and would stop everything else |
| | **In a thread per task, one at a time per repository for the merge** | Chosen |
| When a base has moved | Reject the patch | Honest work would be paid for twice |
| | **Apply it to the new base and run the gates there** | Chosen: results are bound to the base, so nothing old is reused |
| What a retry is told | The failed agent's own account | Text written by an agent that may be wrong or hostile |
| | **Gate codes and locations only** | Chosen |
| What the agent may run | Nothing but its editor | It would pay a rejection for each lint finding |
| | **The repository's environment and the gates' tools, read-only** | Chosen: they hold no secret and no verdict |

## Decision

1. **The cell** runs the real agent in a workspace holding the base, plus the rejected patch on a retry. Z1 makes the patch from
   the clean copy (0013) and writes the commit message itself.
2. **The gate phase** is evaluate, then integrate. It "passed" when the change has merged. A rejection carries its findings.
3. **`needs`.** A task is ready when every task it needs has merged. When one parks, those that need it wait, and the spec
   counts as not finished.
4. **Overlap.** Two tasks of one repository whose allowed paths meet never run at the same time.
5. **The rejection report** for the next try has one line per finding: gate, code, location. Messages are left out, because
   they can quote the change. A location is cut to a path, a line and a test name of a fixed alphabet. A mutant's line is
   given; what it became is not.
6. **What does not travel:** the failed agent's words, its commit text, the tools' output.
7. **Placement of cost.** Model spend is known per cell from the gateway's ledger. Gate time is recorded per gate.

## Consequences

- On a retry the agent sees that a type error is at a line, not what the error is. It can run the tool itself.
- The rejected patch does travel, as the workspace's files. It is untrusted, and is judged again from the start.

## Re-evaluate when

- M4 shows retries failing for lack of the message: then fixed texts per code, written by the factory, never the tool's.
