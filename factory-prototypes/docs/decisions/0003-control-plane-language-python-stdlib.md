# 0003 Host control-plane language: Python 3.12, standard library only

Date: 2026-12-14
Capability: Z1 control-plane building blocks (gateway, broker, DNS sink, monitor, ledger, orchestrator)

## Status

Adopted for prototypes. Re-open before any component leaves prototype status.

## Context

The control plane is trusted code holding the model key. Its own supply chain
is part of the attack surface, and it has to be easy to read and replace.

## Options considered

| Option | Dependencies | Notes |
|---|---|---|
| Python 3.12, stdlib only | None at runtime; pytest for tests | Readable, fast to change; `http.server` is not production grade |
| Python with aiohttp or httpx | Several | Better streaming and concurrency; more supply chain |
| Go | None (static binary) | Strong for proxies; slower to iterate on a prototype |
| An off-the-shelf LLM proxy | Many | See 0006 |

## Decision

Python 3.12 from Homebrew, standard library only at runtime, managed by `uv`.
The only dependency is `pytest==8.4.2`, used for tests. The in-cell helpers
(`shared/cell`, `shared/stub_agent`) are also stdlib only and run on the
image's Python 3.11.

## Consequences

- `ThreadingHTTPServer` is fine for one operator and a few cells. It is not a
  production gateway.
- The control plane listens on all interfaces, so the cell network's host
  address can be used before it exists. Each connection is checked against
  the run registry and refused (and logged) unless it comes from a
  registered run network or loopback.
- Exit path: every component sits behind the same HTTP and ledger contracts,
  so it can be rewritten one at a time.

## Re-evaluate when

A component moves toward production; concurrency beyond a few cells; L2.
