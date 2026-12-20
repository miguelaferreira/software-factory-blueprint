# 0079 P10: a fetch deadline that is a wall-clock limit, and conditions that name the sandbox

Date: 2026-12-19
Capability: fetch control (Z1); measurement records, P10 scope
Slug: `p10-fetch-deadline-and-conditions`
Amends: `p10-host-fetcher-with-address-checks` point 4. Review round 1, findings S4 and S5, brief K3.
Code (planned): `prototypes/p10-token-economics/src/p10/fetch.py`, `measure.py`

## Status

Adopted for P10. The corpus is not fetched again: it is frozen, and the fix is for whoever reuses the fetcher.

## Context

- The fetcher gives each connection a socket timeout equal to the time left when it opened, and looks at the
  deadline only between 64 KB reads. A server that sends a byte just inside each timeout holds a fetch far past 20
  seconds.
- `measure.conditions()` named the sandbox only in the model-free records. The final M1, M3, M4, M5 and M7 records
  say `"sandbox": null`, though every delivery behind them came out of it.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Deadline | **Before every read, set the socket's timeout to the time left; refuse with `timeout` when none is left** | Chosen. One read can no longer outlive the deadline, whatever the server's pacing |
| | A watchdog thread that closes the socket | Works; more moving parts than a timeout that shrinks |
| Read size | **Read at most 16 KB at a time** | Chosen with it: `read(n)` blocks until `n` bytes or the end, so a smaller read is a more frequent check |
| Conditions | **Every record carries the sandbox's name, version and profile hash** | Chosen |

## Decision

1. The fetcher's response read loop sets the socket timeout to the time left before each read and raises
   `timeout` when the deadline has passed. Reads are 16 KB.
2. `measure.conditions()` always records the parser sandbox: name, version, and the hash of its profile with paths
   replaced by their roles, plus the cache version of every transform job.
3. The final M1, M3, M4, M5 and M7 records are written again from the stored results, with no model call, and the
   earlier ones are listed as superseded.

## Consequences

- A slow but honest server that would have finished in 25 seconds is now cut at 20. That is what the record always
  said.
- A record's conditions now change when the profile does, which is the point.

## Re-evaluate when

P11 builds the real stage 3.
