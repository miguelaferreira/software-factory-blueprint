# 0040 Hardening from the pull request review: reap in a finally, manifests fail closed, a total merge function, the isolation code in the gate-set version

Date: 2026-12-17
Capability: G0, merge function, test command, gate-set version (Z1)
Builds on: 0028, 0032, 0035
Code: `shared/factory/orchestrator.py` (`_run_tests`), `prototypes/p14-gate-core/src/p14/g0.py`, `merge.py`, `store.py`,
`adapters/static_analysis/python_ruff_mypy/adapter.py`

## Status

Adopted for P14. Findings of Copilot's review of the PR (security ones only; style comments are not acted on in a
prototype) and review brief I4 of 17 Dec 2026.

## Context

Copilot reviewed the PR twice. Round 1 of the design review did not pick up its comments; the ones with a security
consequence are here. Three it raised are decided elsewhere: the scope key (0033), the exported tree (0037), the unbounded
output (0038).

## Options considered

| Finding | Options | Verdict |
|---|---|---|
| The reap is skipped when `runtime.run` raises, so a test-user process can outlive a failed exec and its later entries are counted as outside the window | Reap only on success; **reap in a `finally`** | The `finally`: the reap does not depend on how the exec ended |
| `pyproject.toml` is read only for PEP 621 tables; Poetry, uv, PDM and Hatch declare and redirect dependencies in their own tables | Parse each tool's format; **refuse a change to any of them** | Refuse: the formats are many and move; the rule says what it does not read |
| `package.json` `overrides`, `resolutions` and `pnpm.overrides` replace what an allowed package resolves to | Parse them with the plain-spec rules; **refuse a change** | Refuse, for the same reason |
| A manifest of the wrong shape (`project = "x"`, `"dependencies": []`) raises out of G0 | **Catch the structural errors and refuse** | A hostile manifest must not crash the gate |
| The gate-set version omits the sandbox adapters that implement mounts, `NETWORK_NONE`, timeouts and cleanup | **Hash the interface and the adapters** | Included |
| `decide` can raise on a record whose `details` is a list (brief I4) | Wrap in a catch-all; **validate the shape first** | Validate, answer `evidence-incomplete` |

## Decision

- `_run_tests` reaps the test user in a `finally` around the exec. A failed exec, or a reap that cannot be asked, stops the
  cell as a survivor would.
- G0 refuses a change to a pyproject table of a tool (`tool.poetry`, `tool.uv`, `tool.pdm`, `tool.hatch`, `tool.flit`,
  `tool.pipenv`: `dependency-tool-section`) and to an npm resolution control (`overrides`, `resolutions`, `pnpm`,
  `bundleDependencies`: `dependency-resolution-control`). Both lists are in the policy. An unchanged table is not a change.
  Structural errors in either manifest are `dependency-manifest-unreadable` findings.
- `RUNNER_FILES` gains `adapters/sandbox/interface.py`, `bounded.py` and each runtime's `adapter.py`.
- `merge.decide` validates the evidence's shape before it reads it (a dict, results of dicts with dict `keys` and `details`,
  a list of findings, string paths and tree) and answers `evidence-incomplete` otherwise; it cannot raise on a record that
  parses as JSON.
- G1's `tool-timeout` message says what happens: "no result, counted as a failure".
- The corpus rows of the record are the candidates of `CORPUS`; the control that G0 must stop under the wrong scope is
  counted with the controls.

## Consequences

- A change to an adapter's isolation invalidates earlier gate results, which is the point; so does any edit of the
  sandbox adapters that has nothing to do with isolation. The files are small and change rarely.
- A legitimate change to a Poetry table is refused until a rule for it exists; it goes through a person.

## Re-evaluate when

A task type needs to edit tool-specific dependency tables on purpose, or the sandbox adapters grow code that has nothing to do
with isolation.
