# P2, the first end-to-end run: summary

Run on 22 to 24 Dec 2026 on one operator machine. The signed records in this folder hold the numbers; this page gathers and explains them.
Figures marked † are computed from the records `every-try` and `second-look`.

**The parts work together, and an accepted change is cheap at this size: $0.11 from an approved spec to a merge, failures included.** Seven
of eight specs went from approval to their last merge with nobody in between. The weak part is G3, not the models: of the 31 changes it
refused, at least 24 were right, and tests that were wrong got through it.

**Conditions.** T2 is Claude Sonnet 5.5, T3 is Claude Opus 5.5, both at effort `medium`; Claude Code 2.1.346; prices $2/$10 and $4/$20 per
million tokens, cache reads $0.10/$0.20. Two repositories (Markdown 3.11.4, `fixture-notes`), eight specs, twenty tasks. Apple container, and
one spec on Podman. Intervals are 90 %, from resampling tasks. With fewer than five tasks there is none.

**The tasks are small**: 3 to 15 model calls, contexts up to 46,000 tokens, a longest cell of 1.5 minutes. Nothing here says what a large task costs.

**Spend.** $14.97 of the $75 cap, over 158 tries: pilot $1.08, full run $13.76, Podman $0.12. The projection was $19.53. $3.80 went to
refused tries. No try was cut, lost or left unjudged.

## 1. What an accepted change costs

All dollars of a group, failures included, over its accepted changes. Part A: one try per run, three runs per task.

| Type | Sonnet: accepted | $ per accepted | Opus: accepted | $ per accepted |
|---|---|---|---|---|
| Feature and fix | 17 of 18 | 0.051 [0.036, 0.070] † | 16 of 18 | 0.150 [0.092, 0.216] † |
| Test-writer | 11 of 18 | 0.093 [0.052, 0.215] † | 7 of 18 | 0.379 [0.168, 1.372] † |
| Refactor | 6 of 6 | 0.064, no interval | 6 of 6 | 0.161, no interval |
| Characterisation | 6 of 6 | 0.078, no interval | 6 of 6 | 0.201, no interval |
| Docs | 9 of 9 | 0.036, no interval | not run | |
| Interface | 1 of 3 | 0.134, no interval | not run | |
| **All** | **50 of 60** | **0.064 [0.049, 0.083]** | **35 of 48** | **0.206 [0.147, 0.295]** |

On the 16 tasks both models did, Sonnet had 40 of 48 accepted and Opus 35 of 48. End to end with escalation (part B), a merged change
cost **$0.107 [0.067, 0.167]**, and a finished spec $0.06 to $0.30.

**Opus's lower acceptance is not worse work.** It writes more tests per change, and G3 refuses a change if any one test is of a form it cannot
alter. Counting what was right, whatever the gates said, Sonnet had 44 of 48 and Opus 46 of 48 †: $0.062 [0.047, 0.079] and
$0.157 [0.122, 0.194] per right change. Sonnet stays about 2.5 times cheaper.

## 2. Where the parts did not fit together

Found by the paid runs. Those found while building are in [the prototype's README](../../../prototypes/p2-end-to-end/README.md).

| What happened | Cause | Owner | Now |
|---|---|---|---|
| 24 test changes refused by G3 (`target-has-no-site`); 20 were right | Each new test needs an expected value the gate can alter, and only a non-empty string or an integer written in the test counts. `""`, `True`, `False`, a named constant or `"a".repeat(80)` do not | Gates (P15, 0053) | Open. A house rule of "no magic strings in tests" would be refused by this gate |
| 4 builds refused by G3 (`changed-line-coverage-fell`), and 1 in the pilot; all 5 pass every held-out example. All are tries at one task, `title-tidy-build` | A guard no test reaches, moved to a line of its own, lowers the share of changed lines that ran, in a file that was at 100 % | Gates (P15) | Open |
| 3 interfaces refused by G3 (`interface-has-behaviour`) | `__all__ = ["preview"]` is an assignment | Gates (P2, 0163) | Open |
| `text-preview` stopped in part B: tests refused twice, build and docs never started | The first row. Neither model got past it in two tries | Gates, scheduler | Open |
| Wrong tests were accepted: 7 of 34 | G3 asks that a new test fails on the base. A test that asks for the impossible does that too | Gates, reviewer (P17) | Open |
| Both models' refactoring refused in the pilot | G1 took a smaller measured value for a new finding | Gates (G1) | Corrected before the full run (0173) |
| The Podman run was refused at first | Another session's gate suite held the factory's ports | Egress gateway | Open: they take turns (0160) |

## 3. The guesses

All under the conditions above.

| Guess | Value | Note |
|---|---|---|
| G1 context at which work gets worse | Not measured | No try went over 46,000 tokens. Acceptance fell from 86 % to 67 % over thirds of context size, but without the test-writer tasks it went from 21 of 24 to 24 of 24 † |
| G3 price of a T3 try over a T2 try | **2.6 [2.4, 2.9]** | The price table alone says 2 |
| G4 first-try acceptance | **T2 83 % [70, 95], T3 73 % [56, 90]** | Held down by G3's rules more than by the work |
| G10 pause rule | **Usable at 1 to 2 times the forecast** | Replay over 8 specs. It flagged every spec that overran. False alarms: 0, 1 and 1 at factors 1, 1.5 and 2 |
| G11 cell time | **Median 0.3 min, 95 % under 1.0, longest 1.5** | For tasks of this size |
| G40 calls that send a read file again | Median 4 | Weak: 9 reads. Agents read files with shell commands, which this does not count |
| G51 clauses per task | Three are workable | 90 % accepted with two, 65 % with three. Counting right work, 57 of 60 and 43 of 48 † |
| G53 budget at what 80 % of comparable tries needed | **Too tight: it would cut 30 % of good tries** | And save nothing on the failed ones |
| G55 spread between runs of one task | **0.19 [0.15, 0.24]**, natural log | The guess was 0.9. The dearest of three runs cost a median 1.3 times the cheapest † |
| G56 gap questions per task | 0 in 158 tries | These specs were written with care; one author |

P2's own guesses: the budgets per try ($1.50 and $3) were never approached, the dearest tries being $0.14 and $0.38. The third try was never used.

## 4. Where should the router start?

**On T2, for every type measured.** Starting on Sonnet and escalating once costs $0.081 [0.055, 0.115] per accepted change; starting on Opus
costs $0.206 [0.147, 0.297]. There is no break-even near 50 %: at these prices starting low wins at any acceptance (the computed point is
below zero, with an upper bound of 36 %). Docs and interfaces ran on Sonnet only.

## 5. Retry on the same model before escalating?

**Yes, once, as a provisional rule.** Eight refused Sonnet tries, five tasks, each continued once on both models with the gate's report:

| Retried on | Accepted | $ per accepted repair | Accepted and right † | $ per right repair † |
|---|---|---|---|---|
| Sonnet | 6 of 8 | 0.067 [0.043, 0.116] | 4 | 0.100 |
| Opus | 8 of 8 | 0.141 [0.086, 0.207] | 6 | 0.188 |

The intervals overlap, and these refusals were mostly about the form of a test, which the report states exactly. Failures of substance may differ.

## 6. Is judging G1 against the base good enough?

**Yes, with 0173.** A whole-tree G1 would have refused 66 of the 119 accepted changes; against the base it refused none of the 150 tries of the
full and Podman runs, and all 20 corpus cases on it end as they should on both runtimes. The runs therefore do not show how often it catches
a real mistake: it met none. What it lets through:

- any finding that was there before, also when the change moves it within the file;
- a measured value (such as complexity) that stays the same or shrinks, even far above the limit.

## 7. How often was accepted work wrong?

| Accepted work | Wrong | Judged by |
|---|---|---|
| Features, fixes and refactors | **0 of 55** | Held-out examples no agent saw |
| Tests | **7 of 34: 21 % [5, 41]** † | Running them against the reference solution, then reading each failure |

Zero of 55 is over only eight tasks, so it does not exclude a task type where builds do go wrong. Part A's builds also had the reference's
tests to work from, not an agent's.

The wrong tests ask for what the spec does not say, or what cannot be: a literal `¶` where Markdown writes `&para;`, 81 characters where the
limit is 80, YAML that does not parse. Four of the seven are repairs of `option-words` tests: the retry fixed what the gate named and kept
the mistake the gate did not see. None of the seven was merged in part B.

**Would a reviewer or held-out tests have caught them?** Not measured directly.

- Held-out examples check behaviour, so they do not catch a wrong test. The build after it would: it cannot pass, and the task parks.
- Reading the diff alone did not work. The operator judged ten accepted builds and refactors, blind to the model: 4 right, 1 wrong, 5 can't
  tell, mostly for lack of context, at about two and a half minutes each. The one called wrong is right as far as we can tell: it
  passes all nine held-out examples, and the methods said to be missing come from Python's `HTMLParser`.
- So a reviewer (P17) needs to run code and see the files around a diff, and tests need the review more than builds do.

## 8. First budgets for a new factory's first ten tasks

For tasks of this size only:

| Setting | Start with | Why |
|---|---|---|
| Forecast per merged change | $0.11 | Part B; ten tasks come to about $1.10 |
| Budget per try | $0.50 on T2, $1.25 on T3 | The dearest accepted try was 5.5 times the median of other tasks of its type and model † |
| Ceiling per spec | 2 times its forecast | One spec of eight went over, at 3.6 times; two would have paused |
| Limit per cell | 15 min | Ten times the longest seen |

Replace them once five tasks of a type are done. Forecasts from other specs were poor one by one: actual cost was 0.3 to 3.6 times the forecast.

## 9. The recordings

All 158 tries are recorded whole (849 calls, 77 MB) under `.factory/p2/recordings/`, readable by the operator only and not in git.
`recordings-index.json` here holds their hashes, sizes and counts. No credential was found in them, and all 158 could be read back and
checked from the files alone.

**P21 still has to record** attacks and hostile goals, long sessions and large contexts, Haiku and any other model, a second agent product, and
network activity beyond the 26 package requests that were refused.

## The hypotheses

| | Hypothesis | Answer |
|---|---|---|
| H1 | A spec goes from approval to merge with no human step | **Held for 7 of 8.** `text-preview` parked at a gate rule |
| H2 | Judging against the base makes the gates usable and lets no corpus attack through | **Held** for G1, after 0173. G3 is now the gate in the way |
| H3 | A T3 try costs 1 to 5 times a T2 try | **Held**: 2.6 [2.4, 2.9] in model dollars; gates cost no dollars |
| H4 | Starting on T2 and escalating beats starting on T3; break-even near 50 % | **First half held; the second did not**: starting low won at any acceptance, with an upper bound of 36 % for a break-even |
| H5 | After a refusal the stronger model repairs more per dollar | **Did not hold**: Sonnet repaired at half the price; the intervals overlap |
| H6 | The same task varies about twofold between runs (0.9 on the log scale) | **Did not hold**: 0.19 |
| H7 | A budget at what 80 % of comparable tries needed works | **Did not hold**: it cuts 30 % of good tries |
| H8 | "Spent plus forecast of the rest passes the ceiling" is a good pause rule | **Held in a replay** of 8 specs; no spec was paused for real |
| H9 | A builder needs 30 to 45 minutes at most, and the gates add little | **First half held; the second did not**: gates took 53 % of the time, cells 34 %, waiting for a gate 14 %. G3's mutants take up to 3 minutes |
| H10 | Acceptance falls as the context fills | **Not measured**: contexts stayed small |
| H11 | Three clauses per task are workable, with at most three gap questions | **Held**: no questions; the lower acceptance comes largely from G3's rules |
| H12 | Under 10 % of accepted changes are wrong | **Held for builds (0 of 55); did not hold for tests (7 of 34)** |
| H13 | One recording of honest work is enough for P21 | **Held for honest work** of this size and these two models |

Proposed wording for the design docs: [DESIGN-CHANGES.md](../../../prototypes/p2-end-to-end/DESIGN-CHANGES.md).

## What this does not show

- One author wrote the specs, references and held-out examples, and the same author read the failing tests.
- A model may remember Markdown's code. The features asked for are not in it; the two planted faults and the refactor have an original.
- "Right" for a test means that the reference passes it. A test that checks too little counts as right.
- The 3 refused interfaces are counted neither right nor wrong. Their only finding is the `__all__` line.
- The second look was added after the results were in, to explain them. It was not in the plan.

## Records

| Record | Holds |
|---|---|
| `20261224T142616Z-m1` to `-m10` | The ten measurements |
| `20261224T142616Z-every-try`, `-spend` | Every try, and the dollars by outcome |
| `20261224T142650Z-second-look` | Refused builds against the held-out examples, and every written test against the reference |
| Records of 22 and 23 Dec | The free checks: references, gate corpus, cells with scripted agents |
