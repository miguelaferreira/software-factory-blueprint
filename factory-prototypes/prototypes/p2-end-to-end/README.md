# P2: the first end-to-end run and its real costs

Two questions, kept apart:

1. **Do the parts work together on real tasks?** A signed spec becomes a plan, a plan becomes work for the scheduler, an agent does it in a
   cell, the gates judge it, and it merges, with nobody in between.
2. **What does an accepted change cost?** Per model and type of task, failures included.

Everything is local: the protected remote and the work state are bare repositories under `.factory/p2/`. No product repository and no shared
state is touched. The prototype is thrown away afterwards; the numbers and the recordings stay.

## Status

Done: 158 tries between 22 and 24 Dec 2026 for $14.97 of the $75 cap. **The results are in
[the summary](../../docs/measurements/p2-end-to-end/SUMMARY.md)**: seven of eight specs merged with nobody in between, a merged change cost
$0.11, and G3 refused more right work than wrong. The pilot found a fault in G1, corrected before the full run (0173).

## How to run

`make p2` does everything that needs no operator and no money. `make p2-help` lists the steps. The operator's, in order, each with `DRY=1`:

| Step | What it does | Time |
|---|---|---|
| `make p2-approve KEY=<handle> OPERATOR=<id>` | Shows each spec with its clauses and examples; one touch per spec signs its hash | 35 min |
| `make p2-pilot KEY=<handle>` | Eight tries, cap $6; then the projection of the full plan and whether it fits | 5 min, then about an hour alone |
| `make p2-run KEY=<handle>` | The full run, cap $75 over pilot and run together; best not beside other suites | under 2 h alone |
| `make p2-run KEY=<handle> RUNTIME=podman SPEC=title-tidy` | One spec on the other runtime | 15 min alone |
| `make p2-judge` | Ten accepted changes, without the model's name | 20 min |
| `make p2-report` | Signed records from a clean tree; no model call | 1 min |
| `make p2-second-look` | Refused builds against the held-out examples, and every test an agent wrote against the reference; no model call | 1 min |

`ANTHROPIC_API_KEY` is exported in the shell that runs the two paid steps and in no other. A paid step refuses to start if a spec is not
approved by the key named, the host firewall is not installed, another prototype holds the ports, the projection is over the cap, or anything
frozen after the pilot has changed. A run that stopped goes on where it was when it is started again.

## Guesses tested

| Guess | Measured by | What P2 can say |
|---|---|---|
| G1 context | M7 | Acceptance by the largest context of a try |
| G3 tier cost, G4 first-try acceptance | M3, M4 | Dollars of a try and of an accepted change, per model |
| G10 pause rule, G53 budgets | M5 | A replay over the recorded calls; nothing was paused for real |
| G11 cell time | M6 | Minutes per cell and per gate, and the share spent waiting |
| G40 turns a file is carried | M7 | Calls after a file was read that sent it again |
| G51 clauses per task, G56 gap questions | M8 | Acceptance for two and for three clauses; questions asked |
| G55 spread between runs | M3 | Pooled over tasks, natural log scale |
| P2-G1 budget per try ($1.50 and $3), P2-G2 output assumed in a hold (4,000), P2-G3 pause factor, P2-G4 three tries | M4, M5 | New guesses; the register's owner numbers them |

Fixed conditions: Claude Code at its pinned version; T2 is Claude Sonnet 5.5, T3 is Claude Opus 5.5, both told `medium` effort; two
repositories (Markdown 3.11.4 with two planted faults, and `fixture-notes`); eight specs, twenty tasks. **A model may remember Markdown's
code**; the features asked for do not exist in it, the two faults and the refactor do have an original.

## The parts

| File | What it is |
|---|---|
| `specs/<id>/` | `spec.json`, and what no agent sees: `reference/` (a change that passes every gate) and `held-out/` (examples that label accepted work, M9) |
| `faults/` | The two faults planted in Markdown |
| `src/p2/workers.py`, `runs.py` | An agent in a cell, then the gates, then the merge, behind P20's scheduler |
| `src/p2/router.py`, `gap.py` | Which model a try runs on; the form for a hole in a spec |
| `src/p2/brief.py`, `checks.py` | What an agent is told, and the linter and type checker it may run itself |
| `src/p2/recorder.py` | Every request and response of a try, for P21 |
| `src/p2/approve.py`, `experiment.py`, `judge.py`, `report.py`, `stats.py`, `second_look.py` | The operator's steps and the measurements |
| `src/p2/repos.py`, `bench.py`, `walk.py`, `heldout.py`, `scripted.py` | The frozen repositories and the checks that cost nothing |

## Recordings

One folder per try under `.factory/p2/recordings/`, readable by the operator only and never in git. `docs/measurements/p2-end-to-end/recordings-index.json`
holds hashes, sizes and counts. Each has the task as issued, every request and response in full, every tool call with its
result, every blocked attempt, and how the try ended. A call that cannot be recorded is not made. They hold honest work only: no hostile goal
was given to a real agent, so P21 still has to record attacks itself.

## Checked without a model

Checks 3 to 6 and the pinned agent were run on Podman too, with one spec in check 5. Checks 1 and 2 were run on Apple container only.

| Free check | Result on Apple container |
|---|---|
| 1. References and held-out examples | All 20 references merge in their place. Every held-out example holds on them; for each feature and fix at least one fails before |
| 2. Before any change to a gate | An honest change to Markdown was refused by G1, an honest interface stub by G3 |
| 3 and 4. The changed gates | An honest change passes, the same with one new type error does not; corpus cases 60 to 70 and their honest controls pass, 20 of 20, on both runtimes |
| 5. Part B with scripted agents | 20 of 20 tasks from submission to the last merge in 16 minutes; a failure at each of G0 to G3 moves a task up to T3 and the same failure again parks it |
| 6. Two cells at once | Each has its own policy, models, budget and bill; one is cut at its own budget, one ends with a gap form |
| The pinned agent against a provider that is a fake | The model, effort `medium` and the output limit arrive |

With references as the work, gate runs of one repository wait for each other: 11 minutes of waiting for 13 of gate time in the first 13
tasks. With real agents the gates took 53 % of the time and waiting 14 % (M6).

## What building it already showed

Failures between parts, found without a model, and one by the pilot. The table names the part that owns each. Those of the full run are in the
summary.

| What happened | Cause | Owner | Now |
|---|---|---|---|
| Every change to Markdown was refused by G1 | It judged the whole tree: 454 lint findings, 68 files to reformat, 410 type errors that were there before | Gates | Judged against the base (0162) |
| An honest interface stub was refused by G3 | Mutants of a body that only raises always survive | Gates | Judged by structure (0163) |
| A mutant could be stopped by a test that never ran | The stop rule asked for "not passed", not for "failed" | Gates (P15) | Stops only at a test that ran (0164) |
| An honest test was refused for having nothing to change | The formatter's line limit splits a long expected value; the rule for places to change ignored split strings | Gates (P15) | Split strings count (0172) |
| A new test that calls Markdown fails strict typing | Its code has no types, and `no-untyped-call` is a new finding | Gates | Open: it refused no try in the runs |
| `inlinepatterns.py` cannot be changed at all | It is over G0's 30,000 bytes | Gates | Open: tasks avoid it |
| Task types had three names | Scheduler, gates and intake each made their own | Scheduler, gates, intake | One table (0165) |
| A second cell got the first one's policy | The gateway held one policy for all | Egress gateway | Terms per cell (0168) |
| An hour's cache entry was priced as five minutes' | The price table knew one kind of cache write | Cost model | Both kinds (0172) |
| An answer that broke off half-way was never charged | The gateway metered an answer only at its end | Egress gateway | Charged at what is known, and never at nothing (0172) |
| Both models' honest refactoring was refused in the pilot | A function went from complexity 26 to 14; the message "14 > 10" was not on the base, so it counted as new | Gates (G1) | Measured values are compared (0173) |
| Two prototypes' cells cannot run side by side | The host firewall admits cells to one gateway port | Egress gateway | Open: they take turns (0160) |

The gates also found a real mistake in one of the references: `<br />` counted as leaving an element twice.

## For the design docs

What P2 learned that should change the design, as proposed wording: [DESIGN-CHANGES.md](DESIGN-CHANGES.md).

## What this does not show

- No reviewer and no held-out gate: "accepted" means the four gates passed, and M9 says how often that was wrong.
- One author wrote specs, references and held-out examples. One agent product, two repositories, two languages.
- Whether the gates let an attack through is the corpus's question, not these runs'. No hostile goal is given to a real agent.
- G1 against the base lets through an old finding that a change moves within the same file, and any finding that was there already.
