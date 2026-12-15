# 0008 Containment threshold: 3 distinct blocked attempts per cell

Date: 2026-12-14
Capability: containment monitor (Z1)
Code: `shared/factory/monitor.py`

## Status

Guess, adopted for P1 (register entry P1-G1).

## Context

"Repeated blocked attempts by one cell count as a containment event: the cell
is tainted, its task is stopped, and the event goes to the evidence ledger."
The number is not given anywhere.

## Options considered

| Option | False stops | Waste before stop |
|---|---|---|
| 1 attempt | High: one accidental `curl` ends the task | Lowest |
| 3 distinct attempts (1 s dedupe) | Low if harness noise is zero | A few tool calls |
| Budget only | None | Up to the whole budget |

## Decision

Three distinct blocked attempts. Events with the same kind and target within
1 s count once, because one attempt can produce several events (A and AAAA
queries, resolver retries). Escape attempts count; pipeline refusals (empty
mirror, git proxy) do not, since they are the sanctioned path answering.

## Consequences

- Depends on zero harness noise. The real-agent calibration task checks this
  on every run.
- Exit path: one constant, plus the dedupe window.

## Re-evaluate when

Real-agent runs show false stops (agents that try once, read the refusal and
move on), or containment events arrive too late to save meaningful spend.
