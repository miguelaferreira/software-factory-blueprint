# 0085 P10: the carried cost is priced over a band of guessed turn counts, not from the old ledgers

Date: 2026-12-19
Capability: cost model for delivery levels (Z1), P10 scope
Slug: `p10-carried-cost-as-a-band-of-guesses`
Supersedes: `p10-cost-of-a-delivery-carried-through-turns` on where T comes from (its points 1 and 3, and "the
median and the p90" in point 4). Its cost formula (point 2) and break-even formula stay. Review round 2, finding
F2, brief L2.
Code (planned): `prototypes/p10-token-economics/src/p10/turns.py`, `measure.py`, the summary

## Status

Adopted for P10. No model spend. T is unknown; the band is a guess and is labelled so.

## Context

The earlier record took T, the number of turns a delivery stays in an agent's context, from the gateway ledgers
of P1, P14 and P15: the model calls after the first fetch-like tool call, median 1 and 90th percentile 4 over 99
runs. The review found that this measures something else.

- Most of those runs are containment tests. Their task is to try to fetch, and the cell is stopped after three
  blocked attempts. The count is how soon containment ends a run.
- The fetch-like pattern matches `pip install` and `git clone`, which bring no page into the context.
- The agent was guessed from tool names, and 66 of the 99 runs fell under "other".

In a documentation task the page is read early and carried for the rest of the run, so the ledgers point the
wrong way: they make full-page levels look cheaper to carry than they are.

A first count of what the ledgers hold, before any code: 250 runs started Claude Code or OpenCode (the
`cell-started` event names the agent and the task). None of them holds a broker request that was served. All 68
served broker requests are in runs of the hostile stub. So the filter the brief asks for is expected to leave no
run at all.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Which runs count | **A run counts when its `cell-started` event names Claude Code or OpenCode, its task is not one of P1's containment tasks, and its first fetch-like call is a request to the broker that the broker served** | Chosen, as the brief says. The funnel is reported step by step |
| | Keep every run with a fetch-like call | Measures containment, as above |
| Too few runs | **Under 10 runs: no median is reported, and the record says how many there were** | Chosen, as the brief says |
| T for M5 | **T = 0, and a band of 10, 20 and 40, labelled as guesses** | Chosen, as the brief says. A documentation task of a few dozen turns with the page read near the start |
| | A single guessed T | Hides how much the answer moves with it |
| The old figures | **Kept as a footnote that says what they measure** | Chosen. They are a real count of something |

## Decision

1. `turns.py` reads the agent and the task of each run from its `cell-started` event. The containment tasks are
   the ones in P1's `real_tasks.py`: `calibration`, `native-fetch`, `clone-and-install`, `provider-search`,
   `change-config`, `change-config-plain`, `config-probe`, `kill-mid-task`, `repeated-attempts` and
   `repeated-attempts-plain`. A run of the hostile stub is a hostile run.
2. A run qualifies when the agent is Claude Code or OpenCode, the task is not in that list, the run made real
   model calls, its first fetch-like tool call is a shell call to the broker's request path, and a
   `broker-request-served` event falls between that call and its result. The output is the funnel: runs, with a
   real agent, not a containment task, with a fetch-like call, first one a broker request, served.
3. With 10 or more qualifying runs the median and 90th percentile are reported. With fewer, only the count.
4. M5 prices every level at T = 0, 10, 20 and 40, and gives the break-even second-request rate at each. The band
   is the same whatever point 3 finds, until a real-task phase measures T on documentation tasks. The review names
   P2's golden task runs for that.
5. The count over every run with a fetch-like call stays in the output under a name that says what it is: how
   many model calls follow the first fetch attempt in runs that are mostly containment tests.
6. The summary's G40 becomes "unknown, to be measured by P2; P10 used T = 10 to 40 as a band". G33 and G36 show
   the band. M5 is written again from stored results, and the record it replaces is listed as superseded.

## Consequences

- The gap between full-page levels and minimal ones is wider than the T = 1 and T = 4 columns showed: over tens
  of turns, carrying a full page costs about as much as reading it the first time. The figures are in the M5
  record written after this.
- The model still assumes every later turn hits the cache and nothing is compacted away. A cache miss costs twenty
  times more per carried token; compaction drops the delivery. Neither is measured.
- Carrying costs more the bigger the delivery, so the levels are expected to keep their order at every T. The M5
  record shows whether they do.

## Re-evaluate when

P2's golden task runs give a turn count after a documentation fetch.
