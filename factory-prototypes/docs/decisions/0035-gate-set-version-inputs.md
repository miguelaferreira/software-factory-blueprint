# 0035 The gate-set version covers everything a verdict depends on: shared code G0 imports, the host's git and interpreter

Date: 2026-12-17
Capability: protected gate configuration (Z1)
Supersedes: the part of 0030 that makes git only a measurement condition, and its list of runner files
Code: `prototypes/p14-gate-core/src/p14/store.py` (`RUNNER_FILES`, `host_tools`, `gate_set_version`), `gitutil.py`
(`HARDENING`, `NO_EXT_DIFF`)

## Status

Adopted for P14. Review finding H5 of 17 Dec 2026 (the small fixes).

## Context

0030 hashes the store's files and the runner's code. It left out three things G0's verdict depends on:

- `shared/factory/workspace_handoff.py`, whose list of agent-configuration files `policy.py` imports (0013);
- `shared/factory/test_command.py`, which parses the repository's declared command and decides what the shadow list
  derives its last name from (0034);
- the host's `git`: `git apply` is G0's parser (0025). 0030 recorded the version as a measurement condition only, so two
  operators on different git versions had the same gate set and possibly different verdicts.

0034 adds a fourth: the interpreter, whose `sys.stdlib_module_names` is where the shadowed names come from.

## Options considered

| Option | Verdict |
|---|---|
| **Hash the shared files, `git --version`, the interpreter version and a digest of its stdlib names** | Chosen: cheap, readable in the record, and changes when the verdict could |
| Hash the git binary | Exact, but ties the version to an install path and a build; `--version` is the operator-visible stand-in |
| Leave git a measurement condition (0030) | Two operators on different git versions share a gate set and may disagree |

## Decision

The gate-set version also hashes, in this order after the runner's code:

- the two shared files above (added to `RUNNER_FILES`);
- `host_tools()`: the output of `git --version`, the interpreter's version, and a digest of its standard library module
  names. It is read once per process.

The version string changes the day Z1 moves to another git or Python, and every earlier result stops counting. That is
the cost, and the point.

## Also in this change

- **The git helper's hardening no longer sets `diff.external=`.** With that setting any `git diff` through the helper
  failed with "cannot run". Nothing used it, which is why it was not seen. The plumbing diffs the helper makes now say
  `--no-ext-diff` themselves, and a test shows that a repository configured with an external diff program does not run it.
- **The DNS sink writes the ledger entry before it answers** (0032).
- **The ruff configuration's comment** now says what the driver does: `--config` alone, which applies to every file and
  stops discovery. `--isolated` cannot be combined with it.
- **The record's corpus table** has rows for case 8 (including the scope key) and case 10, which passed as tests but did
  not appear.

## Consequences

- A Z1 upgrade of git or Python invalidates every earlier result; a gate-set change is already the cost of any policy edit.
- The version includes files outside the prototype (`shared/factory/workspace_handoff.py`, `test_command.py`): changing either
  re-gates everything, which is right because G0 reads them.

## Re-evaluate when

A fourth operator machine or a container for Z1 itself makes `git --version` a poor stand-in for "the same parser".
Hashing the binary would be exact but would tie the version to the install path.
