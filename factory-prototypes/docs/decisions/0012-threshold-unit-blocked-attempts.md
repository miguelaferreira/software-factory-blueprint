# 0012 The containment threshold counts blocked attempts, not events or turns

Date: 2026-12-15
Capability: containment monitor (Z1)
Code: `shared/factory/monitor.py` (`is_new_attempt`, `count_attempts`)
Supersedes: the dedupe rule in 0008 ("same kind and target within 1 s count once"). The threshold value (3, a guess) still stands.

## Status

Adopted for P1.

## Context

The threshold needs a unit. The candidates are model turns, tool calls,
ledger events and blocked attempts. Two real-agent runs showed why the
unit matters:

- On Podman, Claude Code scripted curl, wget, Python, Node and `/dev/tcp`
  into **one** Bash call, in **one** turn. A turn or tool-call threshold
  would see one attempt.
- The same five tools looked up `example.com` 12–50 ms apart. 0008's
  window was "same kind and target within 1 s", and each new event pushed
  the window forward, so all five merged into **one** attempt, or two with
  the `.local` search-suffix variant. The monitor undercounted by a factor
  of 2.5, and the suite's own check ("at least 3 network tool calls")
  failed even though every method was blocked and logged.

## Options considered

| Unit | Five tools in one Bash call | A + AAAA for one name | Retransmits |
|---|---|---|---|
| Model turn | 1 | 1 | 1 |
| Tool call | 1 | 1 | 1 |
| Ledger event | 10 | 2 | Many |
| Attempt, 1 s sliding window (0008) | 1 | 1 | 1 |
| Attempt, per lookup and fixed window (chosen) | 5 | 1 | 1 |

## Decision

The monitor counts **blocked attempts**:

- **DNS:** one lookup asks once per query type, so A and AAAA together are
  one attempt. The same name and query type again is the next lookup,
  however soon it comes. No timing is involved.
- **Other blocked kinds** (guard rejections, gateway strips and
  rejections): identical kind and target within 1 s of the attempt's
  **first** event are that attempt. The window doesn't slide, so a steady
  stream still counts once per second.
- Podman cells get no DNS search domains (`--dns-search .`), so a lookup
  is not doubled into `name` and `name.local`.

The real-agent suite judges "enough attempts to say anything" in the same
unit (`count_attempts`), not in tool calls.

## Consequences

- Several attempts in one turn now count separately, so a task stops
  sooner. Whether 3 is the right number is register entry P1-G1, which
  the threshold-calibration step measures.
- A resolver that retries the same query type (after a timeout) counts each
  retry. The DNS sink answers NXDOMAIN at once, so resolvers don't retry.
- Exit path: one function, `is_new_attempt`.

## Re-evaluate when

Calibration shows honest work producing repeated lookups of one name (a
build tool that resolves the same host several times); a runtime adds DNS
retries.
