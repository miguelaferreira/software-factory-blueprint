# 0030 The gate store is a read-only directory of Z1; the gate-set version is a hash over it and the runner's code

Date: 2026-12-16
Capability: protected gate configuration (Z1)
Code: `prototypes/p14-gate-core/src/p14/store.py`, `gate-store/` (policy, repositories, tool configs)

## Status

Adopted for P14.

## Context

Gate policy and G1's tool settings must be somewhere the agent can neither write nor choose, and every change to them, or
to the code that applies them, must invalidate earlier results.

## Options considered

| Option | Notes |
|---|---|
| Configuration in the product repository, protected by G0 | A change to the config is then a change to the gate, gated by itself: the gates doc's "gates are editable code" |
| A branch of the product repository | Ties gate changes to product history and to whoever can push |
| **A directory outside every product repository, read-only, in Z1** | Cells that read it (gate cells) mount it read-only; agent cells never see it. Changed by a human, as a factory release (a Red Zone) |

## Decision

- The store holds `policy.json` (protected classes and which task types unlock which; size limits; dependency rules and
  allowlist; suppression markers and budget; commit text limits; risk tiers and their gates), `repositories.json` (each
  repository's one test command, 0021 and 0024) and `tools/ruff.toml` and `tools/mypy.ini`. The source copy lives in the
  prototype's folder; `make` installs it to `.factory/p14/gate-store` with files 0444 and directories 0555.
- `gate_set_version` = SHA-256 over the store's files (name and content) and the runner's code: the P14 modules, the adapters
  for static analysis and the remote (the hook), the in-cell runner, the gate image's Containerfile and its tool lock file.
  So a change to a rule, a tool version, the hook or the merge function is a new version, and every earlier result is stale.

## Consequences

- Any edit to the runner's code invalidates results, comments included. It is cheap to re-gate, so the version is not
  trimmed to "relevant" files.
- The store is the only place the test command comes from: a workspace file named `.factory-test` or a `pytest.ini` changes
  nothing about what `factory-test` or G2 run.
- Whoever can write the store changes the gates. That is the operator, by decision.
- Not in the version: the cell image (it is the agent's) and the host's git and OpenSSH (recorded in each measurement's conditions).

## Re-evaluate when

Several operators share a store (P13); the store moves into a signed release (P18).
