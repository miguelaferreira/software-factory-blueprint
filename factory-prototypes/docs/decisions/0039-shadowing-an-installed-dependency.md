# 0039 G0 protects the module names of everything the gate image installs

Date: 2026-12-17
Capability: G0 admission (Z1), gate image
Builds on: 0034
Code: `shared/gate/installed_modules.py`, `shared/gate/lock/installed-modules.json`, `shared/gate/lock/requirements.in` and
`.lock`, `prototypes/p14-gate-core/src/p14/gatelock.py`, `policy.py` (`ShadowRules`), `store.py`

## Status

Adopted for P14. Review finding I3 of 17 Dec 2026; the gap 0034 listed as open.

## Context

0034 protects names from the standard library, the test frameworks and the test command. A top-level `yaml.py` was still
admitted under the `wide` scope: product code and tests that `import yaml` then get the worker's module instead of PyYAML.
The case that matters is a dependency the tests use to assert or to fake time and the network (`hypothesis`, `freezegun`,
`responses`): shadowing it weakens the tests without touching a protected path.

## Options considered

| Option | Verdict |
|---|---|
| **The names come from the gate image: `top_level.txt` or `RECORD` of every installed distribution, kept in a lock file the build is checked against** | Chosen: derived, not listed; the same convention as the apt and agent lock files |
| A list of import names in the policy, next to the allowlist | Hand-written; the distribution name and the import name differ (`pyyaml` and `yaml`) and the list would drift |
| Derive the names in Z1's own interpreter | Z1 does not have the repository's dependencies, and its packages are not the image's |

## Decision

- The gate image installs the policy allowlist's dependencies (`pyyaml==6.0.2`, hash-pinned in `requirements.lock`) in
  its tool environment, so G2 can run tests that import them.
- `installed_modules.py` runs in the image and prints the top-level module names of every installed distribution.
  `python -m p14.gatelock` runs it and writes `shared/gate/lock/installed-modules.json` (15 names: `yaml`, `_yaml`, `mypy`,
  `ruff`, `pip`, `setuptools` and the rest). G0's shadow list is the union with the standard library, the frameworks and the
  command's first module. A missing file is an error, not an empty list.
- The file, the script and the lock are part of the gate-set version (`RUNNER_FILES`), so a new dependency or a new tool
  invalidates earlier results. A container test fails if the image says anything other than what the file says.

## What was checked

Corpus case 11 gains `yaml.py` and a `hypothesis/` package, both stopped by G0 (`hypothesis` was already a framework name;
`yaml` is new). Unit tests check that every name in the lock file is shadowed, and that `blog/yaml.py` is not. Container
tests: the lock file equals the image's own list; `import yaml` works in a gate cell.

## Consequences

- The list is the gate image's, not each repository's: one image serves every repository, so a repository with a module
  named like another repository's dependency is refused too. That is the safe side, and it ends when P15 builds an
  environment per repository.
- The tools' own distributions (`mypy`, `ruff`, `pip`, `setuptools`) are shadowed too: `import mypy` in the tests is not
  what the repository means either.

## Re-evaluate when

A repository needs a dependency the allowlist does not name, or P15 installs each repository's dependencies in its own
environment (the derivation then runs per environment).
