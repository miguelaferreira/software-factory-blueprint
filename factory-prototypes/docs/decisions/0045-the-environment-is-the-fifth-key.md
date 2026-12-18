# 0045 The environment is the fifth key of every gate result

Date: 2026-12-17
Capability: hash-bound gate results (Z1)
Supersedes: 0033 on the key list (four keys become five)
Builds on: 0027, 0030, 0035, 0044
Code (planned): `prototypes/p14-gate-core/src/p14/results.py` (`Keys`), `pipeline.py`, `merge.py`,
`prototypes/p15-test-integrity/src/p15/envs.py`

## Status

Adopted for P15. Written before the code.

## Context

G1 type-checks against the repository's dependencies, G2 and G3 run tests that import them, and G0's shadow list is
derived from them (0044). A result therefore depends on the bytes of the environment, and the brief asks for the
environment's digest to be a key of every G2 and G3 result, or part of the gate-set version.

The lock file is in the tree, so the patch hash and the base already fix which lock was used. They do not fix which bytes
were installed from it: a cached environment can be rebuilt, damaged or swapped between a gate run and the merge.

## Options considered

| Option | Verdict |
|---|---|
| **A fifth key, `environment`, on every result** | Chosen. Per repository and per lock, like the thing it describes; one more equality in the merge function |
| Fold every environment's digest into the gate-set version | The gate-set version is one hash for the whole store. A lock change in one repository would invalidate the results of every other repository, and the version could not be computed without knowing every repository's current lock |
| Record the digest in `details` of G2 and G3 only | Then the merge function compares nothing: a result made with one environment would count for a candidate whose environment has since changed |
| A key on G2 and G3 only | G0 (shadow list) and G1 (types) depend on it too; four keys on some results and five on others makes "the keys match" two rules |

## Decision

- `Keys` is (patch hash, base, gate set, scope, environment). `environment` is
  `sha256("factory-environment-v1" || repository environment digest || tool environment digest)` for the candidate's
  repository and tree, or the fixed string `none` when no environment could be resolved (the lock was refused by G0, or
  the build failed). A result with `none` can only be a failed one.
- `evaluate` resolves the environment before G0 (0044's order: validate the lock, then build or reuse), so all results
  of one evaluation carry the same five keys.
- `integrate` recomputes the fifth key the way it recomputes the others: from the candidate's bytes as they are now and
  the environment Z1 holds now, verified against its recorded digest. It never builds at merge time; an environment that
  is missing or fails its digest check makes the key differ, and the merge function answers `stale-result`.
- The merge commit carries a `Factory-Environment:` trailer next to the other four.

## Consequences

- A lock change invalidates earlier results twice over (patch or base, and environment). A rebuilt or damaged cache
  invalidates them once, which is the case the key exists for.
- P14's records, tests and the remote hook's trailer list change from four keys to five, in place.
- Two operators can only share results if their environments have the same digest. That is the reproducibility question
  M6 measures.

## Re-evaluate when

Builds turn out not to be reproducible across machines (the key would then have to be the lock hash plus an attested
build, not the digest of the bytes), or environments are shared through P13's manifest.
