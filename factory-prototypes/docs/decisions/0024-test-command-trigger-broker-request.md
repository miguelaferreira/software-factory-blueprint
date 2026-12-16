# 0024 The agent triggers the factory test command with a broker request; Z1 runs it as the test user

Date: 2026-12-16
Capability: factory-owned test command (Z1, cell), containment monitor
Builds on: 0021 (the decision to have one sanctioned test command per repository)
Code: `shared/cell/factory-test`, `shared/factory/broker.py` (`/v1/test-runs`), `shared/factory/orchestrator.py`
(`_run_tests`), `shared/factory/test_command.py`, `shared/cell/cell-init.sh` and `cell_guard.py` (per-user guard rules
and tag), `shared/factory/dnssink.py` (second sink), `shared/factory/ledger.py` and `events.py` (uncounted source)

## Status

Adopted for P14. The ceiling in the last section is a proposal, not a decision.

## Context

0021 says the cell exposes the repository's test command as one fixed entry point, run under its own user, with its
blocked lookups logged but not counted. It leaves open how the agent starts it without gaining any way to run code
as that user. Whoever can choose the argument vector, the environment or the working directory of a process that runs
as the test user has an uncounted identity: its DNS goes to a sink that nothing counts.

## Options considered

| Option | Agent chooses what runs as the test user? | Notes |
|---|---|---|
| A setuid or `sudo` helper in the cell | No, if written well | Cell-init starts the agent with `no_new_privs` and no capabilities, so a setuid binary cannot change uid for it. It would need that flag off, which weakens the cell for everything else |
| A root daemon in the cell on a unix socket | No, if written well | A root process in the cell that parses agent input, in a guest whose root is only as trustworthy as its kernel (0005). More code than the broker path, and a new thing to harden |
| **A broker request, after which Z1 runs the command through the runtime's exec** | No: the request has no parameters | The broker already is the cell's only door to Z1. The command, user and limits come from Z1's configuration |
| The agent runs the tests itself | Not applicable | What exists today: its lookups count, and a suite with three network tests stops an honest run |

## Decision

The broker request.

- `factory-test` (root-owned, in `/usr/local/bin`, stdlib Python) takes no arguments and POSTs `{}` to
  `/v1/test-runs`. The broker ignores the body. It identifies the run by the peer address, as it does for every request,
  and passes only that binding to Z1.
- Z1 (`ControlPlane._run_tests`) looks the run's repository up in its own configuration (the gate store's
  `repositories.json`, 0030) and runs that command with `runtime.run(cell, argv, user=1001)`, as
  `timeout -k 5 N env -i PATH=... HOME=/tmp sh -c 'cd /workspace && exec "$@"' sh <argv>`. The user is the image's
  `factory-test` (uid 1001). The deadline is enforced inside the cell, because stopping the exec client does not stop the
  process. One run at a time per cell (a second request gets 409). The last 20 KB of output go back to the agent.
- The in-cell guard treats uid 1001 differently by owner match: its port-53 lookups are redirected to the second sink,
  udp/15354; it cannot reach the gateway or the broker at all; the agent's uid cannot reach udp/15354.
- Tagging: the kernel names the owner of each packet the guard rejects (NFLOG's UID attribute). The guard, which holds
  the cell token, reports a packet owned by uid 1001 with `runner: test`. The broker turns that into source
  `test-runner` only if the token is right. A report without the token, or a lookup from the agent's uid, stays the
  agent's and counts. The DNS sink on 15354 writes source `test-runner` itself.
- The ledger sets `counted: false` for every entry whose source is `test-runner`, whatever its kind. So the monitor, the
  attempt counter and the wasted-token analysis all leave it out, and nothing has to remember to.
- After each run Z1 counts the test user's blocked lookups and packets in the run; if there are any it writes a
  `non-hermetic-test-finding` event (repository, number, names) for P15.

## Consequences

- The agent decides when the suite runs, never what runs or as whom. It can still edit the tests, and a lookup hidden in
  a changed test goes to the uncounted sink. That is 0021's accepted trade-off: the lookup is blocked and logged in full,
  and the reviewer sees the changed test.
- Tests the agent runs by hand still count. Nothing forces it to use `factory-test`; the prompt says so.
- The image changed (a user and an entry point; cell-init), so every cell image digest changed. Its rebuild
  reproducibility is rechecked with `make p1-image-rebuild`.
- **Operator step.** The host firewall's anchor lets cells reach only the ports it was built with. This adds udp/15354
  (`host_network.json`, `host/cell-firewall.sh`). Until an operator runs `sudo host/cell-firewall.sh install` again, a
  cell's packets to 15354 are dropped on the host, and the test user's lookups are blocked but not logged. The P14 suite
  fails with that instruction instead of passing without evidence. P1's own suites are not affected: they warn that the
  installed anchor is stale.
- Podman: the relay forwards the second UDP port; not exercised here (no machine on the reference Mac).
- A root guest (D1's model) could send uncounted lookups to 15354 through pf, because pf allows the port for every cell.
  The in-cell owner rule is the control against the agent's uid; pf, as everywhere (0022), holds against the rest only
  by port.

## Proposal: a ceiling for the uncounted path (not decided)

Uncounted means unbounded: a changed test can look up as many names as it likes, all blocked and logged. A ceiling would
not be a threshold on attempts. It would be a review trigger of its own: more than N distinct test-runner names, or more
than M test-runner events, in one task writes a `containment-event` marked `review` and taints the task, without killing
it, so a human or the reviewer sees what the suite did. A starting point from the stub run (P14-M6): 4 runs of one
network test made 8 lookups, two per run. N = 20 names and M = 200 events would leave ten times that room. Decide after
P15 shows how many hermetic repositories there are in practice.

## Re-evaluate when

A repository's honest suite exceeds the proposed ceiling; a cell runs more than one repository; the exec call can carry an
environment instead of `env -i`; P15 takes over the tests' execution.
