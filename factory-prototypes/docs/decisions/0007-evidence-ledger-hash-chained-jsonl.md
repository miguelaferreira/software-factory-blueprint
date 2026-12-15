# 0007 Evidence ledger: hash-chained JSON lines

Date: 2026-12-14
Capability: evidence ledger (Z1)
Code: `shared/factory/ledger.py`

## Status

Adopted for P1.

## Context

Every blocked attempt must be logged where the agent cannot reach it, in a
form that shows tampering. At L1, evidence is shared through git.

## Options considered

| Option | Tamper evidence | Dependencies |
|---|---|---|
| Hash-chained JSON lines | Chain breaks on any edit, deletion or reorder | None |
| SQLite with triggers | None by default | sqlite3 (stdlib) |
| A transparency log (Rekor, Trillian) | Strong, third-party verifiable | Service |

## Decision

An append-only JSON-lines file per session. Each entry holds the SHA-256 of
the previous one, so `verify` finds any break. The chain head goes into the
signed run manifest, which binds the ledger to the operator's signature.

## Consequences

- Ledgers live in `.factory/ledgers` (local, not committed). Measurement
  records carry the head hash, so a ledger handed over later can be checked.
- Exit path: entries are plain JSON and can be replayed into any store.

## Re-evaluate when

Several operators need one shared ledger (L2), or ledgers grow beyond what
git handles well.
