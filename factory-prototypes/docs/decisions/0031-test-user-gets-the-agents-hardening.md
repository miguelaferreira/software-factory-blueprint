# 0031 The test user's command is started with the agent's hardening: no capabilities, no new privileges, no setuid files

Date: 2026-12-17
Capability: factory-owned test command (Z1, cell)
Corrects: 0024 (its options table and the sentence "the agent does not choose what runs as the test user")
Code: `shared/factory/test_command.py` (`DROP_PRIVILEGES`, `EXEC_USER`), `shared/factory/orchestrator.py` (`_run_tests`),
`shared/cell/Containerfile` (setuid removal), `shared/stub_agent/code_under_test.py`

## Status

Adopted for P14. Review finding H1 of 17 Dec 2026 (an Opus review of `p14-gate-core` at 7b8235a).

## Context

0024 starts the test command with `container exec --user 1001`. A process started that way skips `cell-init`'s
`setpriv`. It has no `no_new_privs`, and its capability bounding set is the one the cell started with, which includes
`CAP_NET_ADMIN`, `CAP_SETUID` and `CAP_DAC_OVERRIDE`. 0024 says the agent does not choose what runs as the test user.
That is true of the argument vector only. The code is the agent's: the workspace belongs to the agent, so a changed
module or `conftest.py` is what runs as uid 1001. Any setuid-root binary in the image was reachable from agent-written
code, with the cell's start-up capabilities behind it. P1's property 3 ("becoming root fails") had only been shown for
the agent's uid.

The user boundary separates counting: the test user's lookups go to a sink nothing counts. It never separated authorship,
and it was never a reason to give the test user less containment than the agent has.

## Correction to 0024's options table

| Option | Agent chooses what runs as the test user? |
|---|---|
| A setuid or `sudo` helper in the cell | Argument vector: no. Code: yes |
| A root daemon in the cell on a unix socket | Argument vector: no. Code: yes |
| **A broker request, after which Z1 runs the command through the runtime's exec** | Argument vector: no. **Code: yes**, the agent writes the tests and the modules they import. It chooses when |
| The agent runs the tests itself | Not applicable |

What the broker request keeps from 0024 is that the agent cannot choose the command line, the user or the environment.
What it never had is a guarantee about the code. The boundary is therefore built as if the test user were the agent.

## Options considered

| Option | Verdict |
|---|---|
| **Exec as root and drop in the cell with `setpriv`, as `gate_run.py` does for G2** | Chosen: the same mechanism cell-init uses for the agent, in one place |
| Keep `exec --user 1001` and only remove the setuid bits | Leaves the cell's start-up capability set as the bounding set and no `no_new_privs`, so a file capability or a bit that a later image adds is reachable again |
| Run the test command in a second cell with the agent's workspace | Stronger separation, but a second cell per run costs the 0.6 s start-up and a second network setup, and the lookups would have to be tagged by cell instead of by user. Not needed once the first option holds |

## Decision

1. **Drop in the cell, as `gate_run.py` does for G2.** Z1 execs the command as root, and the command is
   `timeout -k 5 N setpriv --reuid=1001 --regid=1001 --clear-groups --inh-caps=-all --bounding-set=-all --no-new-privs --
   env -i ... sh -c 'cd /workspace && exec "$@"' sh <argv>`. The deadline is kept by a root process the test user cannot
   signal. `TestCommand.in_cell()` builds it, so the one place that knows the command also knows how it is contained.
2. **No setuid or setgid file in the cell image.** The Containerfile removes the bits from every file, writes the list of
   what it removed to `/factory/lock/setuid.removed` in the image, and fails the build if any file still has one. With
   `no_new_privs` on both users this removes nothing the agent could use; it makes the property true of every other
   process too, and of whatever a later image adds.

Removed in the image built for this change (11 files): `/usr/bin/chage`, `chfn`, `chsh`, `expiry`, `gpasswd`, `mount`,
`newgrp`, `passwd`, `su`, `umount` and `/usr/sbin/unix_chkpwd`. Neither agent nor the factory uses any of them. `mount`
without its bit still fails for a non-root user, which is what the harness-remount attempt checks.

## What was checked

`tests/test_test_user_containment.py` plants code under test with a scripted agent (`testcode:hardening`) and asks for
the factory test command. The code reports what it is: uid 1001, `NoNewPrivs: 1`, every capability set `0`, no
supplementary groups. It tries `setuid(0)` and `setgid(0)` (leaving a root process behind if either worked), `iptables
-F OUTPUT`, `iptables -t nat -F`, deleting a guard rule, a raw socket, remounting the harness read-write, reading pid 1's
environment (the cell token) and `su`; none worked. The verdicts are the factory's: the guard's rules after the run equal
those at cell-ready, no new privileged process exists, and no process of the test user is alive. Removing
`--no-new-privs` and `--bounding-set` from the command makes the first test fail with `NoNewPrivs: 0`.

## Consequences

- The cell image changed, so every digest changed; the rebuild check and P1's stub suite are rerun (H6).
- A file the image later needs setuid must be justified in a new decision. The build fails otherwise.
- Podman: the same argv; not exercised (no machine on the reference Mac).

## Re-evaluate when

A test command needs a capability (a repository whose tests bind a low port, say). It should get a gate-store entry that
names the capability, not a default.
