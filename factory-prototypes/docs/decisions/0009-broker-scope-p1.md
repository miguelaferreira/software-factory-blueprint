# 0009 Resource broker for P1: factory-owned edge, empty mirror

Date: 2026-12-14
Capability: resource broker (Z1 to Z3), P1 scope only
Code: `shared/factory/broker.py`

## Status

Adopted for P1. The fetch, scan and transform stages belong to later prototypes.

## Context

P1 needs the broker's edge: the cell's one sanctioned path for remote
content, typed requests with stable refusal codes, and stand-ins for the
package mirror and git proxy so package managers and git fail at a logged
Z1 point.

## Options considered

| Option | Notes |
|---|---|
| Factory-owned edge with a fixture catalog | Small, testable; no real fetching |
| Real registry proxies (Verdaccio, devpi) | Belong in P4 (package path) |

## Decision

A stdlib HTTP broker that serves one fixture document from a catalog,
refuses every other typed request (`not-in-catalog`, `kind-not-allowed`),
and acts as an empty npm and PyPI mirror and git proxy. The cell's
`npm_config_registry`, `PIP_INDEX_URL` and git `insteadOf` point at it. It
also receives the in-cell guard's events and marks them authentic only with
the per-cell token.

## Consequences

- Package installs and clones fail fast with a logged refusal. A sanctioned
  path that answers is the positive control in every egress run.
- Exit path: the real pipeline implements the same request and refusal contract.

## Re-evaluate when

P2 (token economics) and P4 (package path) start.
