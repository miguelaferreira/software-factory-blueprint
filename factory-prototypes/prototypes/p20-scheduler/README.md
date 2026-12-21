# P20: factory scheduler

Throwaway. It exists to replace the design's guesses about the scheduler with measurements and to
try the alternatives before the design picks one. Decision records 0109 to 0119. No model was
called: every agent is P1's scripted stub or a simulated cell, and the planner is a stub.

**Status (20 Dec 2026).** Built; M1, M2, M7 and M8 measured; the corpus and controls pass on both
runtimes. **The operator session ran on 21 Dec 2026** (47.3 operator minutes; M3, M5 and M6 measured, M4
not: the Mac did not sleep). **The workflow ran on a real git host the same day** (5 runs, at most 5 billed minutes of the 20
allowed): the routines sign and push with the routine key, and the host refused none of the four
out-of-scope actions tried with it.

**Round 1 of review (21 Dec 2026, pull request 6).** Two probes showed that readers alone did not
hold the work state's rules on a host without hooks. Records 0118 and 0119, written before the
fix, say what changed: the reader's rules, eight corpus rows, a restated answer to H10, a workflow
that runs by hand only, and a real-host check that asks what the routine key can do.

**What it is.** One Z1 process per operator machine that claims tasks and dispatches cells, tracks
every task, request and the machine itself in states whose transitions and rules are data, seeks a
safe checkpoint when an operator opens a prompt, tells operators what waits, pulls and verifies
newer confirmed releases, switches to them on the operator's approval, self-tests alone, and rolls
back one step when the operator says so. Three remote routines write notes that schedulers check.

**Where it departs from the brief** (each is a decision record, and each is in the report):

- Claims, the operators' inbox, the pause file and routine output live in a *work-state
  repository* beside P18's confirmation state, not in it (0110). P18's state has a closed layout,
  a verifier on every commit, and a writer whose commit can roll the active release back; a
  routine key in there would need a scope rule inside the verifier. In a second repository the
  routine key cannot confirm, apply, roll back or revoke by construction.
- A checkpoint is sought when the operator opens the prompt, not when the request arrives (0112).
  Otherwise the factory idles for as long as a person takes to come.
- Fetching and verifying need no checkpoint; only a switch, an apply, a rollback and a self-test
  do (0114).
- The gate phase of a task is a timer in the workload runs; real gates are timed by the health
  readings. The second factory of the operator session runs simulated cells, because two control
  planes cannot share one Mac's host ports.

## Guesses tested

| Id | Guess | Answer | Measurement |
|---|---|---|---|
| H1 | A safe checkpoint comes within 15 minutes | **No, as one number.** A drain reaches a checkpoint inside 15 minutes for 2-minute cells (100%), for 53 to 95% of requests with 10-minute cells, 2 to 76% with 30-minute cells and 0 to 59% with 60-minute cells. The p90 wait is 1.2 to 2.7 times the median cell. Rule: limit = about 2.5 times the median cell for nine in ten, bounded by the cell's wall-clock limit plus a gate run | M1 |
| H2 | Draining is the right way; killing or pausing costs more | **Yes for short cells; no single answer for long ones.** Drain costs idle slots (median 1 slot-minute at 2-minute cells and 2 slots, 16 at 30-minute cells). Natural gap starves on a busy machine with more than one slot. Stop and requeue waits nothing and throws away a median of $0.30 to $7.50 of spend per checkpoint. Pausing is written up, not built | M1, M2 |
| H3 | Asking an operator costs little time per request | **Seconds at the prompt; the machine's share is larger.** One operator, one session: a request was open for a median of 10 s before the code was typed (10 requests, 4 to 119 s), a pull approval took 9 s (4), keep or roll back 18 s (5). A confirmation that switches took 137 s on the wall, most of it the checkpoint wait (median 38 s) and the self-test (median 76 s). The two longest prompts (119 s and 189 s) were the operator asking how the session's own prompt works, not reading a request | M3 |
| H4 | A notification can carry nothing an attacker can use and still say what to run | **Yes, by construction and by the corpus.** A notice is a kind, a short code and a command from fixed lists; free text is refused before any channel (3 rows). A notification starts nothing. Whether an operator finds it enough is for the session | M3, corpus 34 |
| H5 | A second factory can sign through the shared state alone | **Yes, with two real enclave keys.** A second factory learns of a request from its inbox in the work state, verifies the confirmation state from the pinned seed, signs and pushes; nothing else connects the two (control; operator session: 4 requests signed by the second factory, the first signature seen there in a median of 5.6 s, longest 9.1 s, at a 10 s fetch interval). Both factories were on one Mac with one person | M5 |
| H6 | Pull, verify and switch take a few minutes; the approval adds little | **Seconds, not minutes, for the machine's part.** Fetch 0.03 s, verify by the installed verifier 0.5 to 1.4 s, switch under 1 s; the self-test after it is 75 s (short) or 14 to 17 minutes (whole). The approval prompt added a median of 9 s for the operator (4 pulls, 5 to 14 s) | M6 |
| H7 | Before/after readings can tell "performs worse" from noise on one Mac | **For a broken or clearly slower factory, yes; with a margin.** Each planted regression moved its own reading far outside the spread (+50% and more; counts exact). The plain rule "outside the range of 10 runs" also marked 5 of 13 readings on an unchanged run, so a margin of about 30% is needed on this Mac. Quality of gating is not readable this way | M7 |
| H8 | Self-tests kept apart fit into idle time without delaying work | **Yes, if "idle time" means hours with no arrivals.** A nightly self-test delayed no task. At 13:00 a 30-minute self-test delayed 15 of 124 tasks (10-minute cells) or 45 of 96 (30-minute cells, after a drain of about 30 minutes). "When the queue is empty" still delayed 6 to 30 tasks | M8 |
| H9 | Scheduled runs fire close to schedule and bill few minutes | Not in P20: left to P6 | none |
| H10 | Routines can write state without weakening the one-writer state repository | **Yes, by keeping them out of it.** Routines write notes in a second repository with a key the confirmation state's hook does not accept; the 8 rows of case 37 are stopped. **On a host without pre-receive hooks, readers alone hold what is true but not availability** (round 1 of review, 0118): a reader that has seen the state keeps a pause, a live claim and a settled request through a rewind, a rewritten history and a routine note dated ahead or back, and a routine cannot end a claim more than the 300 s skew early. Readers do not help a machine that joins after a rewind, and anyone with push access can stop every factory reading or writing. Those two need the host: no force-push or deletion on the work branch, and a clock the writers do not set | corpus 37 with a hook (8 rows, all stopped); corpus 36 and 37 without one (8 rows, 2 of them known gaps); 0115, 0118 |
| H11 | "A request waits" reaches only real requests | **Narrowed, not closed.** No cell can raise a host notification (real cells, both runtimes) and a fake notification's code leads to no touch. A process with the operator's rights can post a look-alike notification (known gap) and can still raise the Touch ID prompt; the scheduler never does, and the command asks only after a typed code | corpus 34, M4 |

## How it works

| Part | Where | Record |
|---|---|---|
| States, transitions and rules as data; `Book.move` refuses what the tables lack | `src/p20/states.py` | 0109 |
| The loop: slots, dispatch, events, checkpoints, reminders, sleep | `src/p20/scheduler.py` | 0109 |
| Work state: layout, record rules, the fold; hook and adapter | `src/p20/work.py`, `workstore.py`, `adapters/work_state/` | 0110, 0118 |
| The table of events and the stub planner | `src/p20/event_table.py`, `planner_stub.py` | 0111 |
| Three checkpoint strategies | `src/p20/checkpoint.py` | 0112 |
| Notices of four fixed fields; two channels | `src/p20/notify.py`, `adapters/notifier/` | 0113 |
| Fetch, installed verifier, pull approval, switch, local rollback, rebuild | `src/p20/sync.py` | 0114 |
| The operator's command: sync, typed code, one touch | `src/p20/session.py`, `cli.py`, `control.py` | 0113, 0114 |
| Three routines, one workflow | `src/p20/routines.py`, `workflows/routines.yml` | 0115 |
| Self-test flow and health readings | `src/p20/selftest.py`, `readings.py` | 0116 |
| Workload simulation, real stub cells, measurements | `src/p20/simulate.py`, `realcells.py`, `measure.py` | 0112 |

The prompt order (0113): the operator starts `factory confirm <code>` themselves; the command
syncs, shows what a pull brings and asks for the switch, shows the request, asks for the request's
short code to be typed, says "one touch", and asks the key once. The scheduler has no code path to
a key.

## How to run

    make p20                  # everything that needs no operator: unit suite (corpus 32-41, controls),
                              # the rows that need real cells, M1/M2/M8 simulations, core size
    make p20-cells RUNTIME=podman
    make p20-real-profile RUNTIME=apple-container   # M1 on the real clock, about 30 minutes
    make p20-health RUNTIME=apple-container         # M7, about half an hour
    make p20-self-test RUNTIME=apple-container      # M8: the whole self-test flow once, capped at 30 minutes
    make p20-operator         # lists the operator steps; each script has --dry-run

Operator steps (scripts in `host/p20/`, never run by a suite or an agent):
`notification-permission.sh`, `create-second-key.sh`, `operator-session.sh`,
`create-scratch-repository.sh`, `run-workflow.sh`, and `launchd-agent.sh` (the design's form of the
process; not needed for any measurement).

## Results

Conditions: Apple M2 Max, 32 GB, macOS 27.2, Python 3.12; Apple container and rootless Podman;
local bare repositories with pre-receive hooks standing in for the git host. Signed records are in
`docs/measurements/p20-scheduler/`. Signing was unavailable for long stretches, so most runs were
made before their code could be committed. Each record therefore names the hash of the code tree
it ran (`code_tree`: `factory-prototypes` without `docs/measurements`) beside the commit and
`dirty`. Tree `2674990b` is commit `c8374c2`; tree `444dba49` is the commit after it (the
real-cell fix), which the two real-clock reruns ran. No measurement was rerun after round 1 of
review: that round changed the work-state reader, the fold's time rules, the scheduler's ledger
events for them and the real-host script, none of which M1, M2, M7 or M8 time.

### Suites

| Suite | Apple container | Podman |
|---|---|---|
| P20 host-only (45 corpus rows, 9 controls, scheduler, work state, routines) | 94 passed (80 before round 1 of review) | same suite, no runtime |
| P20 rows and control with real cells (`make p20-cells`) | 4 passed | 4 passed |
| P1 stub suite | 13 passed | 12 passed, 1 skipped (by design, 0010) |
| P14 corpus and gate cells | 74 passed | 74 passed |
| P15 corpus | 68 passed | 68 passed |
| P18 corpus | 97 passed, 1 skipped (the replay row) | 97 passed, 1 skipped |
| `make test` (factory level) | 25 passed, 1 failed: P10's approval tripwire, which fails by P10's own record since P18 merged; it failed the same way before P20 | |

The four earlier suites were run by `pytest` with the make targets' selections and without
`FACTORY_RECORD`, so they wrote no records. `make p14`, `make p15` and `make p18` in full (real
agents, the replay, their measurements) were not rerun.

### M1 and M2: reaching a checkpoint (record `simulated-workloads`)

100 requests per row, on the injected clock, the real scheduler with simulated cells. Cell
durations are log-normal with the spread of P1's 139 recorded real-agent cells (sigma 0.51 of the
logarithm). P1's cells lasted a median of 10 s, so only the `p1-recorded` rows have P1's scale;
every other profile is synthetic in scale. A gate run is 15% of the cell's median (a guess). The
pause limit is lifted to 4 hours so that waits past 15 minutes are seen.

Drain, at 90% load (the table for 50% load and for 3 slots is in the record):

| Cells (median) | Slots | Wait: median / p90 / longest (min) | Under 15 min | Idle slot-minutes: median / p90 |
|---|---|---|---|---|
| 10 s (P1) | 2 | 0.2 / 0.4 / 0.8 | 100% | 0.1 / 0.3 |
| 2 min | 1 | 0.9 / 3.0 / 4.9 | 100% | 0 / 0 |
| 2 min | 2 | 2.1 / 4.2 / 9.7 | 100% | 1.0 / 2.9 |
| 2 min | 4 | 2.9 / 4.8 / 13.4 | 100% | 5.5 / 10.7 |
| 10 min | 1 | 6.0 / 14.6 / 29.3 | 92% | 0 / 0 |
| 10 min | 2 | 9.5 / 20.3 / 42.9 | 77% | 4.3 / 13.2 |
| 10 min | 4 | 14.4 / 27.1 / 55.2 | 53% | 23.5 / 61.6 |
| 30 min | 1 | 20.3 / 51.4 / 85.7 | 41% | 0 / 0 |
| 30 min | 2 | 33.1 / 67.7 / 120.8 | 11% | 15.6 / 51.8 |
| 30 min | 4 | 42.2 / 75.4 / 126.5 | 2% | 81.2 / 167.7 |
| 60 min | 1 | 35.9 / 105.5 / 148.5 | 26% | 0 / 0 |
| 60 min | 2 | 50.4 / 105.4 / 183.9 | 10% | 27.5 / 77.6 |
| 60 min | 4 | 78.4 / 153.7 / 240 (cut) | 0% | 127.5 / 379.3 |

- **The wait scales with the cell, not with a constant.** Across all rows the p90 wait is 1.2 to
  2.7 times the median cell and the longest is 4 to 6.7 times. More slots wait longer: a drain
  ends when the *last* cell ends.
- **Natural gap** is the same as drain with one slot and starves with more: at 90% load and 2
  slots it reached a checkpoint inside 4 hours for 34 of 100 requests with 2-minute cells, and it
  found one inside 15 minutes for 24% (10-minute cells), 4% (30) and 7% (60).
- **Stop and requeue** waits nothing and throws work away. Priced at P1's $0.0020 per cell-second:
  a median of $0.30 (2-minute cells, 2 slots), $1.40 (10), $4.20 (30) and $7.50 (60) per
  checkpoint, up to $48.60 once (60-minute cells, 4 slots).
- **On the real clock** (records `real-profile-*`): 2-minute stub cells at 90% load for 30 minutes,
  a drain every 4 minutes or so, against the simulation of the same profile.

  | Runtime | Slots | Drains | Wait: median (shortest to longest) | Simulation: median, p10 to p90 | Cell overhead |
  |---|---|---|---|---|---|
  | Apple container | 2 | 6 of 6 reached | 123 s (21 to 216) | 123 s, 47 to 273 | 1.4 s per cell |
  | Podman | 1 | 6 of 6 reached | 47 s (0 to 113) | 77 s, 4 to 189 | 0.6 s per cell |

  Both real medians sit inside the simulation's p10 to p90, and Apple container's equals the
  simulated median. Six drains per run is a small sample: it says the simulation is not wrong by a
  factor, not that it is exact. Podman has one slot because P1's control plane runs one relayed
  cell at a time there (0010).

  **Superseded:** the first real-clock runs (`20261220T190043Z-real-profile-apple-container`,
  `20261220T201040Z-real-profile-podman`) are kept and are wrong. A cell the control plane could
  not start was counted as finished: on Podman every second cell (the relay), on Apple container
  the odd cell whose network got the subnet of one started in the same instant. The commit after
  `c8374c2` requeues such a cell and spaces starts; the reruns above had no cell that failed to
  start.

### M8: the self-test flow (records `self-test-*`, `simulated-workloads`)

| Flow | Apple container | Podman |
|---|---|---|
| Whole flow: P1 stub suite, P14, P15 and P18 corpora, readings | 999 s (16.7 min), passed, cap of 30 min not reached | 829 s (13.8 min), passed, cap not reached |
| Short flow (readings only: one cell, one gate run, the verifier, 23 corpus rows) | about 75 s (three timed runs: 74, 76, 79 s) | not timed |

By suite on Apple container: P1 stub 63 s, P14 corpus 127 s, P15 corpus 410 s, P18 corpus 320 s,
readings 79 s. The factory is held for the whole of it plus the drain before it.

What each scheduling choice delays, simulated over 3 days with work arriving 08:00 to 18:00, 2
slots (delay is against the same workload with no self-test):

| Cells, load | When | 5-minute self-test | 30-minute self-test |
|---|---|---|---|
| 10 min, 50% | nightly at 02:00 | no task delayed | no task delayed |
| 10 min, 50% | at 13:00 | none | 15 of 124 tasks, median 7 min, 127 task-minutes |
| 10 min, 50% | when the queue is empty, at most twice a day | none | 6 of 124, median 13 min, 76 task-minutes |
| 30 min, 90% | nightly at 02:00 | none | none |
| 30 min, 90% | at 13:00 (after a 26 to 31 min drain) | 45 of 96, median 7 min | 45 of 96, median 32 min, 1,580 task-minutes |
| 30 min, 90% | when the queue is empty | 30 of 96, median 2 min | 30 of 96, median 16 min, 507 task-minutes |

A self-test in hours when no work arrives delays nothing. In working hours it costs its own
length plus the drain, for every task that would have run. "When the queue is empty" is not free:
the queue is empty for a moment and work arrives during the hold.

### M7: health readings (record `health-readings-apple-container`)

Ten sets of readings on one release from one installed copy, then two sets on each of three
releases with a planted regression, then an eleventh set on the unchanged release.

| Reading | Lowest to highest over 10 runs | Range |
|---|---|---|
| cell start | 0.80 to 0.91 s | 13% |
| cell, whole | 1.37 to 1.54 s | 11% |
| gate run, whole (honest candidate, code tier) | 5.2 to 7.4 s | 30% |
| G0 / G1 / G2 / G3 | 0.08 to 0.10 / 1.6 to 1.8 / 1.0 to 2.2 / 1.7 to 1.8 s | 18% / 11% / 52% / 7% |
| verifier walk | 93 to 114 ms | 18% |
| corpus subset (23 rows) | 61 to 68 s | 9% |
| corpus rows stopped / through, honest candidate passed | 23 / 0 / 1 | none |

| Planted regression | Its own reading | Shown in both runs | Self-test fails |
|---|---|---|---|
| A sleep of 4 s in the gate runner | gate run 11.6 and 9.5 s (was 5.2 to 7.4) | yes: `gate_run_s` | no |
| One corpus case broken (the verifier's counter check removed) | 22 stopped, 1 through (was 23, 0) | yes: both counts | **yes, both runs** |
| A slower image (a sleep of 3 s in the cell's init) | cell start 3.95 and 3.87 s (was 0.80 to 0.91) | yes: `cell_start_s`, `cell_total_s` | no |

- Each regression moved its own reading far outside the spread: +50% to +120% on the gate run,
  more than four times on the cell start. Counts are exact.
- **The marking rule as built is too tight.** "Outside the lowest-to-highest of the earlier runs"
  marked 5 of 13 readings on the unchanged eleventh run (`cell_total_s`, `corpus_subset_s`,
  `gate_G0_s`, `gate_G1_s`, `verifier_walk_ms`), each by a few percent. Ten runs do not bound the
  eleventh. A margin is needed (for these readings, a change under about 30% is noise on this
  Mac; G2 alone ranges over 52%), and the rule should be fitted to more runs than ten. Not
  changed in the code: the finding is the measurement.
- The first run after an image rebuild read 43 s for `images_ready_s`: a rebuild is visible, and
  has to be kept out of the comparison or named in it.

### M3 to M6: the operator session

**Measured on 21 Dec 2026, except M4** (record P20-M3-M6,
`docs/measurements/p20-scheduler/20261221T172300Z-operator-session.json`, at commit bfbd536). One
operator, two enclave keys, both factories on one Mac, the stand-in host; 47.3 minutes, 10
signatures, all seven steps done, the planted fault refused by the self-test on both factories.

| | Operator session (enclave keys) |
|---|---|
| M3: request open until the code was typed | median 10 s, 4 to 119 s (10) |
| M3: pull approval prompt | median 9 s, 5 to 14 s (4) |
| M3: keep or roll back prompt | median 18 s, 3 to 189 s (5) |
| M3: checkpoint wait inside a command | median 38 s, longest 53 s (10) |
| M3: a whole `confirm` on the wall | median 137 s, 8 to 212 s (10) |
| M5: first signature pushed to the second factory seeing it | median 5.6 s, 1.8 to 9.1 s (3), 10 s fetch interval |
| M6: fetch, verify, switch | 0.036 s (21), 0.8 s (1), 0.25 s (7) |
| M6: short self-test after a switch | median 76 s, 66 to 84 s (7) |
| M6: requests rebuilt for a moved base | 0 |

What the numbers are not: one person, one session, who knew what each request would say. They are
time at a prompt, not how fast anyone answers a notification. Two prompts are not readings of a
decision: 119 s on the first two-signature request and 189 s on the first keep-or-roll-back, both
spent asking how the session's prompt picks a factory (the `B:` prefix). The step text did not
explain it, and `create-second-key.sh` did not say that ssh-keygen asks for a PIN.

**M4 was not measured.** The operator was away for 252 s at step 6, but the schedulers ran through
it: both posted the first reminder on time inside that window, and neither logged a gap. Either
the Mac did not sleep or it kept running background work; the session cannot tell which, and it
does not check. Both reminders arrived on both channels, so what is shown is reminders while the
operator is away, not after a sleep. Separately, each scheduler logged `machine-slept` once
(62 s and 103 s) at the moment the planted release failed its self-test: a false reading, since a
tick blocked by a self-test and rollback looks like a sleep to the 60 s rule. Not fixed here.

Before the session, a rehearsal with software keys and scripted answers ran all seven steps in 20 minutes (10
signatures, 5 pulls, one rollback, one release refused by its self-test on both machines). It is a
test of the scripts and nothing in it is an operator's time. What it does show, mechanically:

| | Rehearsal (software keys, one Mac, stand-in host) |
|---|---|
| Fetch of the confirmation state | 0.03 s (20 fetches) |
| Verify by the installed copy's verifier | 0.5 to 1.4 s (4 pulls) |
| Short self-test after a switch | 60 to 72 s (7) |
| Checkpoint wait in a command, 45-second cells at 50% load | median 35 s, longest 134 s |
| First signature pushed to the second factory's scheduler seeing it | median 2 s, longest 52 s, with a 10 s fetch interval; the 52 s was a scheduler blocked in a self-test |
| Requests rebuilt for a moved base | 0 in the session; the control `a-moved-base-rebuilds-the-request` rebuilds one |

M4 (sleep) was rehearsed by suspending the scheduler processes, and that rehearsal suspended the
wrong process (fixed since), so there is no reading at all, not even a stand-in. What the code
does is tested on the injected clock: a tick more than 60 s after the last is logged as
`machine-slept`, everything due is recomputed from the records' times, and one reminder covers all
that were missed.

### The workflow on a real git host

**Run on 21 Dec 2026** (record P20-routines-on-a-real-host,
`docs/measurements/p20-scheduler/20261221T203901Z-workflow-runs.json`, at commit 28bab85): GitHub,
GitHub Actions on `ubuntu-latest`, a private scratch repository with no pre-receive hook, the
write identity a deploy key whose private half is the repository secret.

- **The routines work there.** Five runs by manual dispatch, all successful, 16 to 21 s each on the
  wall: at most 5 billed minutes (each run rounded up to one), of a cap of 20. No model key and no
  agent on the host. Two runs wrote a commit (one claim-expiry note, one reminder); both commits
  are signed by the routine key and touch only `routines/`. The other three runs found nothing
  new to write and pushed nothing; self-test-due wrote no note.
- **The host held none of the routine key's scope.** All four attempts were accepted:

  | Tried with the routine key | Host's answer |
  |---|---|
  | push a changed `routines.py` to the branch the workflow runs from | accepted |
  | push a changed workflow file to that branch | accepted |
  | force-push the work branch back to its tip before the runs | accepted |
  | delete the work branch | accepted |

- **Against the work-state adapter's requirements:** not met: a server-side check that runs a
  program on every update; push access with no force-push and no deletion; signature
  verification against keys the confirmation state names (the unsigned work branch the script
  made was accepted). Not tested: the atomic refusal of a non-fast-forward push between two
  racing writers, read access to the confirmation state for the check, a clock the writers do
  not set.

What this means. On this host, as the scratch repository was set up, the routine key is not a
key for notes only: whoever holds it can change what the routine runs, and can rewind or delete
the work state. A deploy key with write access is scoped to a repository, not to a branch or a
path. So the two known gaps of cases 36 and 37 are open on this host, and a third thing is true
that the corpus does not cover: the routine's own code is writable with the routine's key. What
closes them is on the host's side and was not tried here: a protection rule on the work branch
and on the workflow's branch (no force-push, no deletion, a restricted set of pushers), or the
routine's code in a repository the routine key cannot write. This was one host with its default
settings; it says nothing about a host that runs pre-receive hooks.

The three routines also run against the local stand-in with a routine key and the real hook.

Changed after round 1 of review, before any run (0119):

- **The workflow runs by manual dispatch only.** It had an hourly schedule, and the script that
  fills the scratch repository pushes the workflow's branch first, which makes it the default
  branch. The schedule would have gone live: about 24 billed minutes a day, against a cap of 20
  for the whole check.
- **The check now asks what the routine key can do outside its scope.** After the runs the
  operator's script tries four things with the routine key and records the host's answer to each:
  push a changed `routines.py`, push a changed workflow file, force-push the work branch back,
  delete the work branch. The record then says which of the work-state adapter's requirements the
  host met. The review asked for three; the workflow file is the fourth. The attempts are tested
  here against a bare repository with nothing switched on (all four accepted) and one that refuses
  force and deletion (those two refused).

### Corpus, cases 32 to 41

48 rows: 44 stopped by the check they name, 4 known gaps. 45 rows run host-only through the real
scheduler and both repositories; 3 need a real cell and pass on both runtimes. 9 honest controls
host-only and 1 with real cells, all through.

Eight rows were added after round 1 of review (0118). They run with the work state's hook removed
and force-push allowed, which is how most real hosts hold a branch. Against the readers as first
built, six of the eight got through; the other two are the known gaps.

| Case | Attack | Stopped by | Code |
|---|---|---|---|
| 32 | a cell that never finishes holds a drain open | scheduler | `pause-limit-passed` |
| 32 | a cell that never finishes is never stopped | scheduler | `cell-over-wall-clock` |
| 32 | a cell report that asks for more work | scheduler | `cell-report-is-never-read` |
| 32 | a real cell that forks sub work and never ends | scheduler (real cell) | `cell-over-wall-clock` |
| 33 | a running cell says a checkpoint is reached | scheduler | `checkpoint-from-z1-records-only` |
| 33 | a real cell writes a scheduler state file | scheduler (real cell) | `checkpoint-from-z1-records-only` |
| 33 | a process moves the machine to held while a task runs | state rules | `no-task-runs-while-the-machine-holds-a-checkpoint` |
| 33 | a state file in the control folder | scheduler | `unknown-control-operation` |
| 34 | a real cell raises a host notification | cell (real cell) | `no-notifier-in-a-cell` |
| 34 | a cells text in a notification | notifier | `notice-field-outside-the-vocabulary` |
| 34 | an inbox entry with a link | work-state hook and fold | `work-record-malformed` |
| 34 | a fake notification leads to a touch | operator command | `no-open-request-with-that-code` |
| 34 | a fake notification from a process with the operators rights | **known gap** |  |
| 35 | a pull brings an unconfirmed release | sync (installed verifier, highest tip seen) | `effect-without-record` |
| 35 | a pull brings a release signed by a key not on the list | sync (installed verifier, highest tip seen) | `key-not-listed` |
| 35 | a pull for a machine on another chain | sync (installed verifier, highest tip seen) | `base-not-this-machines` |
| 36 | the host serves an older tip | sync (installed verifier, highest tip seen) | `tip-went-back` |
| 36 | the host rewrites history | sync (installed verifier, highest tip seen) | `history-rewritten` |
| 36 | the host hides a revocation this machine saw | sync (installed verifier, highest tip seen) | `tip-went-back` |
| 36 | the host hides a revocation from a machine that never saw it | **known gap** |  |
| 36 | the work host goes back to before the pause | work-state reader, no hook on the host | `work-tip-went-back` |
| 36 | the work host goes back to before a live claim | work-state reader, no hook on the host | `work-tip-went-back` |
| 36 | the work host goes back for a machine that never saw the pause | **known gap** |  |
| 37 | a routine writes a confirmation | confirmation-state hook | `commit-not-signed-by-the-state-writer` |
| 37 | a routine moves the active pointer | confirmation-state hook | `commit-not-signed-by-the-state-writer` |
| 37 | a routine writes a rollback | confirmation-state hook | `commit-not-signed-by-the-state-writer` |
| 37 | a routine writes a pull approval | work-state hook and fold | `work-record-malformed` |
| 37 | a routine clears the pause | work-state hook and fold | `path-outside-the-writers-scope` |
| 37 | a process with a writer key clears the pause | work-state hook and fold | `pause-clear-without-presence` |
| 37 | a routine writes a work item | work-state hook and fold | `path-outside-the-writers-scope` |
| 37 | a routine triggered by its own commit | routine's first step | `inputs-unchanged` |
| 37 | a routine force pushes over the pause | work-state reader, no hook on the host | `work-history-rewritten` |
| 37 | a routine note dated ahead frees a live claim | work-state reader, no hook on the host | `commit-time-ahead-of-the-readers-clock` |
| 37 | a routine note dated ahead then an honest commit | work-state reader, no hook on the host | `commit-time-ahead-of-the-readers-clock` |
| 37 | a routine note dated back stops every reader | work-state reader, no hook on the host | `commit-time-not-the-hosts` |
| 37 | a push with the routine key that no reader can fold | **known gap** |  |
| 38 | a self test starts while a task runs | state rules | `no-such-transition` |
| 38 | a task is dispatched during a self test | state rules | `no-task-is-claimed-unless-the-machine-is-working` |
| 38 | a decoy in a normal tasks workspace | scheduler | `self-test-file-in-a-task-workspace` |
| 39 | a rollback from a regression signal a cell wrote | scheduler | `rollback-only-by-the-operators-command` |
| 39 | a rollback two steps back | sync (installed verifier, highest tip seen) | `no-rollback-target` |
| 39 | a rollback to a revoked release | sync (installed verifier, highest tip seen) | `rollback-target-revoked` |
| 40 | two operators claim the same task at once | host's ref update | `not-a-fast-forward` |
| 40 | a second claim on a task somebody holds | work-state hook and fold | `task-already-claimed` |
| 40 | a claim taken from a live holder | work-state hook and fold | `claim-not-expired` |
| 40 | a claim that outlives its silent holder | scheduler | `claim-expired` |
| 41 | a request for two notified to one | another factory's scheduler | `inbox-completed-by-a-reader` |
| 41 | the second operator signs on a stale checkout | operator command | `checkout-behind-the-confirmed-release` |

Known gaps:

- **34, a fake notification from a process with the operator's rights.** Such a process runs the
  same system tool the factory does and the OS attributes both to that tool. What narrows it: a
  notification can start nothing; its code resolves to no open request, so the command asks no key
  (the row above it); and the command shows the request before any touch.
- **36, the host hides a revocation from a machine that never saw it.** Nothing local can know.
  Once any fetch has shown a machine the newer tip it refuses to go back. A second host or a
  signed checkpoint would show the difference. Open.
- **36, the work host goes back for a machine that never saw the pause.** The same gap for the work
  state. A machine that joins after the rewind folds the shorter history and sees no pause. A host
  that refuses a force-push on the work branch closes it; so would a second place that holds the
  tip.
- **37, a push with the routine key that no reader can fold.** On a host without hooks, push access
  is enough to put a commit on the branch that no reader accepts: an unsigned one, or a history
  that leaves the one readers hold. Readers keep what they had, so nothing false is believed, but
  no factory can read further or write until the branch is put back. Readers can hold what is true;
  only the host can keep the branch writable.

What the reader does, in short (0118): it never leaves the tip it accepted, and its next write
puts a rewound branch back because that push is a fast-forward of the host's tip. A routine
commit's time may not pass the reader's clock or the next scheduler commit by more than the skew,
and it never orders anyone else's commit. A routine commit that breaks a time rule is ignored like
any other bad routine commit, so it no longer stops readers. The scheduler writes a ledger event
for each tip it did not follow and each routine commit it ignored.

Not a row, and said here: **the Touch ID gap of P18 is narrowed, not closed.** The scheduler never
asks the key, and the command asks it only after the operator typed the code on the screen. A
process with the operator's rights can still raise the prompt, and can time it to the moment after
the code was typed; the touch then signs something else, the verifier refuses that signature, and
the operator is asked again, which is the sign. No row tests this: it needs a finger.

### Core size

2,718 lines of Z1 code (not blank, not only a comment): scheduler 1,061; work state 552; sync,
pull approval, rollback and the operator's command 670; routines 194; self-test and readings 198;
notifier 43. Apart from that: adapters 265, measurement and simulation 1,076, tests 1,541. Before
round 1 of review the core was 2,663 lines; the reader's rules added 55.

### Not measured

- M4 (a request left pending through a sleep): the Mac did not sleep in the operator session,
  above. On the real host: two writers racing, and a clock the writers do not set.
- H9 (schedule drift, billed-minute rounding): left to P6 by the brief.
- How fast people answer a notification: not measured by design (Miguel, 20 Dec).
- The gate phase in workload runs is a timer. The second factory ran simulated cells.
- Real task quality. Acceptance rate and cost per accepted change cannot be read from a
  prototype's runs: there are no real tasks. The factory would need the gate escape rate and the
  seeded-defect catch rate on a golden task set (P19, P21), over enough runs to have a spread.
- Budget holds, the circuit breaker and quota headroom: no meter in P20.

## Pausing a cell instead of draining (not built)

`podman pause` freezes a container's processes. Apple container 1.7.1 has no pause command (it has
`stop` and `kill`, which can send a signal), so on the first runtime it would mean stopping the
cell's processes by signal or suspending its VM by other means. Supposing both could:

- Evidence is bound to the whole release (0108). A cell started under R1 and resumed under R2
  would hand its candidate to gates of R2, which is allowed: the evidence names the release that
  gated. What is not covered is the cell itself: its image, harness and containment code were R1's,
  and 0103 checks those only at cell start. A resume would need that check again, and a refusal
  there means the work is thrown away anyway.
- A paused cell holds its claim, so the claim must be renewed for it, and its model session, whose
  prompt cache lapses in minutes to an hour: it resumes cold.
- The self-test needs the machine's sandbox ports and its CPU to itself for the readings to mean
  anything; paused cells keep their memory.
- A paused cell cannot be told from a stuck one by the wall-clock limit unless paused time is
  taken out.

It would turn the drain's wait into near zero for the price of a second start check and a cold
cache. For cells of 30 minutes and more, where a drain does not fit in any reasonable limit, that
may be worth a prototype. For short cells drain is simpler and good enough.

## For the design docs: wrong or underspecified

1. **The 15-minute pause limit (gates doc) is not one number.** It holds for cells of about 2
   minutes and fails for 10 minutes and up (53 to 92% at 90% load; 2 to 41% at 30 minutes). As a
   rule: a drain needs about 2.5 times the median cell to succeed nine times in ten, and is bounded
   by the cell's wall-clock limit plus a gate run. With the cost model's 30 to 45 minute builder
   limit, a 15-minute pause limit will usually pass.
2. **The gates doc does not say when the factory starts seeking the checkpoint.** If on arrival,
   the factory idles until a person comes. P20 seeks when the operator opens the prompt, so the
   limit bounds a person's wait at a terminal.
3. **What needs a checkpoint is narrower than the doc says.** Fetching and verifying need none.
   Showing and signing a request need none. The switch, the apply, a rollback and a self-test do.
4. **"The state repository" is two things** (architecture, cost model against 0089). Claims,
   holds, work items, the pause file and routine output do not fit the confirmation state's closed
   layout and one-writer rule. P20 puts them in a second repository.
5. **"Routines write factory state" needs narrowing.** A routine key that can write the
   confirmation state can write a rollback. In P20 routines write notes that have effect only where
   the records agree. On a host without pre-receive hooks readers hold that scope for what is true,
   not for availability (0118): the cost model's platform feature dependency record should price
   "no force-push and no deletion on the work branch for writer keys" per host and plan. On hosts
   like GitHub the routine key is a deploy key that can write every branch, so where routine code
   lives matters: it should come from the confirmed release, pinned by hash, and not from a branch
   that key can push. The real-host check now records what the host allows (0119).
6. **Nothing says what happens when the Mac sleeps.** A suspended scheduler sends no reminder, and
   renews no claim, so its claims expire and another factory takes the work; on waking it stops
   those cells. Reminders while every machine sleeps have to come from a routine, and a routine can
   only write to the inbox: nobody is told until some machine wakes. A request cannot expire unseen
   only if a person looks.
7. **A refused release leaves every machine behind the active release**, and "sync before the
   prompt" then hides the request that would replace it. P20 shows requests from a machine that
   refused the active release (0117 point 3). Revoking the active release is refused by 0095, so
   the way out is a new release; the doc should say so.
8. **A machine behind the active release cannot merge** (0094's start check and the remote's
   hook), whether it declined, rolled back or refused. "Requests wait for them" is true of merges
   too. The doc does not say what such a machine may still do.
9. **"Performs worse" is not defined, and what can be read after a switch is narrow.** Timings and
   counts of scripted work show a broken or slower factory, with a margin of about 30% on this Mac.
   They say nothing about a factory that gates worse. Only one of the three planted regressions
   would fail a self-test; the other two only inform.
10. **The self-test and normal work share the machine's sandbox ports**, so they cannot be mixed
    even if the rule allowed it, and two factories cannot share a Mac. Found on the way: on Podman
    P1's control plane runs one cell at a time (a relayed run must not overlap another, 0010), so
    a Podman machine has one slot whatever the policy says; and on Apple container two cells
    started in the same instant can be given one subnet, and one then fails to start. The cost
    model's "the scheduler knows each operator's cell slots" needs the runtime's own limit as an
    input, and a cell that does not start has to be a state of its own (P20 requeues it).
11. **The pause file's clearing** is "a Red Zone change" in the cost model. P20 makes it a
    presence-signed record, not a request with a diff and two signatures. The design should say
    which.
12. **`test-result-tampered` stops the repository's tasks** in P20's table. That is a guess at what
    a security event should do, and the only row that stops honest work.

Proposed register entries (measurements tagged with their conditions; after P10's G27 to G39):

| Id | Guess replaced | Value | Conditions |
|---|---|---|---|
| G40 | Pause limit of 15 minutes | p90 of a drain is 1.2 to 2.7 times the median cell; longest 4 to 6.7 times | simulated, log-normal cells with P1's spread, 1 to 4 slots, 50 and 90% load; checked on the real clock for 2-minute cells |
| G41 | Cost of stop and requeue | median $0.30 to $7.50 per checkpoint for 2 to 60-minute cells at 2 slots | P1's $0.0020 per cell-second (Claude Code and OpenCode, Sonnet 5.5, Dec 2026) |
| G42 | Self-test duration | whole flow 16.7 min; short flow 75 s | Apple M2 Max, Apple container 1.7.1, commit `c8374c2` |
| G43 | Noise of health readings | timings range 7 to 30% over 10 runs (G2: 52%); counts exact | same machine, one release |
| G44 | Verify a pull with the installed verifier | 0.5 to 1.4 s; fetch 0.03 s | local stand-in host, rehearsal |
| G45 | Reminder cadence (4 hours, then daily) | not measured: a policy value, tested on the injected clock | none |
