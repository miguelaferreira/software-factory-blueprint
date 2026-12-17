# 0026 G1 runs ruff and mypy in a gate cell with no network; G2 runs the declared test command in another

Date: 2026-12-16
Capability: static analysis (G1), minimal behaviour gate (G2), gate cell
Code: `adapters/static_analysis/interface.py`, `adapters/static_analysis/python_ruff_mypy/adapter.py`,
`prototypes/p14-gate-core/src/p14/g1.py`,
`g2.py`, `gatecell.py`, `shared/gate/` (image, in-cell runner, lock file)

## Status

Adopted for P14, for Python. P15 adds a second ecosystem as a second adapter.

## Context

G1 must run format, lint and types with configuration from the protected gate store, never from the repository, and with
no network. G2 must run the repository's sanctioned test command on base plus patch in a fresh cell with no agent and no
network. Neither may run on the host.

## Options considered

| Capability | Options | Chosen |
|---|---|---|
| Format and lint | ruff, flake8 plus black, pylint | **ruff 0.14.10**: one static binary, formatter and linter, selectable rules, a lock file with hashes |
| Types | mypy, pyright (Node), pytype | **mypy 1.19.1**: pure Python wheels, strict mode, no Node in the gate image |
| Where tools run | The host; the agent's cell; a gate cell | **A gate cell**: the runtime's cell on `none` for its network, a read-only tree at `/work`, the store read-only at `/store` |
| How tools get their settings | `--isolated`; `--config` and explicit file lists | **`--config` and every file named.** ruff refuses `--config` together with `--isolated`, and with `--config` it reads no discovered file |

## Decision

- The gate image (`shared/gate/Containerfile`) has the cell image's base and Debian snapshot, python3, and a venv with
  ruff and mypy from `requirements.lock` (hashes pinned, built for linux/aarch64 and Python 3.11).
- `gate_run.py` runs the steps of a job in the cell as uid 1000, no capabilities, `no_new_privs`, a clean environment and
  a deadline per step, and prints one result line. Z1 reads that line from the cell's log. A cell that does not end in time,
  or prints no line, or prints two, gives no result, and the gate says `missing`: fail closed.
- ruff and mypy get `/store/tools/ruff.toml` and `mypy.ini` and a list of every `.py` and `.pyi` file in the result tree,
  so no exclude rule (ruff skips `build/`, `dist/` and `venv/` by default) can leave a file unchecked. Tested with files
  in those directories and with hostile `pyproject.toml`, `setup.cfg`, `mypy.ini` and `.ruff.toml` in the tree.
- G1 first counts the suppression markers the patch adds (policy patterns, `noqa`, `type: ignore`, skip decorators and the
  like), against a budget of zero. Only a patch that changes a source file runs the tools; one that does not (docs-only)
  has nothing for them to find.
- G2 runs the repository's command from the store (0030) in a second gate cell, with `PATH` without the gate tools.
  Pass: it succeeded and reported at least one test run. Fail: it failed or hit its deadline. Missing: it succeeded and
  reported none, or the cell gave no result. Every G2 result carries `integrity: unverified (P15)`: the tests run in the
  same process tree as the code under test, which can print anything.

## Consequences

- A gate cell starts in about 0.6 s and a G1 or G2 run takes 1 to 2 s (P14-M2, P14-M3).
- Types are checked on the whole tree each time, not only on the diff. Slower on large repositories; exact.
- The gate image has no tests of its own beyond the corpus; its tool versions are recorded in every measurement.
- A hostile tool could itself be the attack (a compromised ruff wheel). Hashes pin it; the cell has no network and no secrets.
- Files that are not `.py` or `.pyi` (scripts without an extension) are not checked; policy could name them.

## Re-evaluate when

A second ecosystem arrives; the tools' output formats change (the adapter parses ruff's concise lines and mypy's
`file:line: error:` lines, and fails closed on output it cannot parse); P15 replaces G2's result collection.
