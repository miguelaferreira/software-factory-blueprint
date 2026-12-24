# 0165 P2: one list of task types, and a scope that covers the whole task

Date: 2026-12-22
Capability: scheduler and gates, task format
Slug: `p2-task-types-and-the-scope-of-a-task`
Builds on: 0033 (scope is a key), the intake design (the task extends the scope manifest)

## Status

Adopted for P2. Written before the code.

## Context

Three parts name task types and differ: the intake schema, the gate store and the scheduler (`dependency` and
`dependency-update`, `interface` and `stub`; the gate store knows no `interface`, `refactor` or `prepare`). And `Scope`
reads five fields of a task and drops the rest without a word, so a gate result earned under one spec would count under another.

The schema files the brief points to are not in this repository. This record uses the names in the intake design document.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Names | Rename everywhere | Signed evidence and P20's records carry the old names |
| | **The schema's names, mapped in one table** | Chosen |
| Extra fields | Keep them beside the scope | Nothing would bind a result to them |
| | **In the scope, so in its hash** | Chosen |
| Unknown fields | Ignore them, as today | How this went unseen |
| | **Refuse them** | Chosen |

## Decision

1. `shared/factory/task_types.py` holds the types (`interface`, `test-writer`, `feature`, `characterisation`, `refactor`,
   `docs`, `dependency`, `prepare`, `typing`) with each part's name for them. A type a part has no name for is refused there.
2. The gate policy gets two types: `interface` (0163) and `refactor`, which has exactly the rules of `feature`.
3. `Scope` gets `spec` and `plan` (hashes), `clauses`, `risk`, `budget_usd` and `model`. All are in its hash, so in the
   fourth key of every gate result. A scope without them hashes as before, so earlier evidence keeps its meaning.
4. `Scope.from_json` refuses a field it does not know.

## Consequences

- A changed spec, budget or model makes earlier gate results useless for the task. For the spec that is the point. For the
  model it means a retry on another model is judged afresh, which it is anyway, since its patch differs.
- The intake design wants a result to stay valid under an older spec version when its clauses did not change. P2 does not
  build that; no spec changes during a run.

## Re-evaluate when

- The schema files arrive: the names are checked against them, in that one table.
- P22 amends a spec while its tasks run.
