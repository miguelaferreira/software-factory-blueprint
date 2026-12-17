# 0044 One dependency environment per repository, lock file and base image, built by Z1 in a build cell

Date: 2026-12-17
Capability: dependency environments for gate cells and the factory test command (Z1)
Builds on: 0019 (reproducible images), 0026 (gate image), 0039 (installed-module list)
Supersedes: 0039 on where the installed-module list comes from (the repository's own environment, not the gate image)
Code (planned): `adapters/environment/interface.py`, `adapters/environment/python_pip/`, `adapters/environment/node_npm/`,
`prototypes/p15-test-integrity/src/p15/envs.py`, `shared/gate/Containerfile`, `shared/gate/env_build.py`,
`prototypes/p14-gate-core/src/p14/gatecell.py`, `g0.py`, `store.py`, `shared/factory/orchestrator.py`

## Status

Adopted for P15. Written before the code.

## Context

P14's gate image carries ruff, mypy and PyYAML in one virtual environment. Every repository shares it, so G0 refuses a
module named like any dependency of any repository (0039's stated cost), a second ecosystem would grow the image again,
and a change of one repository's dependencies rebuilds the image and so changes the gate-set version for all of them.

An environment is built from a lock file, and a lock file is repository content that an agent on a `dependency-update`
task may change. So the build takes hostile input, and it is the one step that needs the network.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Where the build runs | **A build cell: Z1 starts a disposable cell from the gate image, with egress, an input directory holding only the validated lock (and the manifest it needs), and an empty output directory** | Chosen. No agent, no repository code, no gate store and no secrets are in it. The installer parses hostile bytes inside a cell instead of on the operator's host, and the wheels and binaries are picked for the cell's own platform (linux, aarch64, the cell's Python) without cross-platform flags |
| | The host, with `uv pip install --target --python-platform` and `npm ci --os --cpu` | Runs package managers on the operator's machine, needs them installed there, and depends on cross-platform resolution flags behaving the same as a native install |
| | An image per repository (`FROM gate`, `RUN pip install`) | One image per lock hash in the runtime's store, on each runtime; a build needs the runtime's builder and its network; the agent cell could not use it without becoming a second image per repository too |
| | In the gate cell or the agent cell at first use | Ruled out by the brief: those cells have no network, and the agent's cell is the agent's |
| What is fetched | **Only what the lock names, by hash: wheels only for Python (`--only-binary=:all: --no-deps --require-hashes`), `npm ci --ignore-scripts` for Node, with the factory's own `npmrc`** | Chosen. No source build, no install script, no dependency resolution at build time |
| | Allow sdists or install scripts for an allowlist | Runs fetched code in the build cell; the pipeline doc allows a per-package allowlist, nothing here needs one yet |
| How cells get it | **A read-only mount** (`/env`; Node packages also at `/node_modules`) | Chosen. The same bytes in the gate cell and in the agent's cell |
| | Copy into each cell | Slower, and writable |
| Tools (ruff, mypy, `tsc`, Biome) | **A second environment per ecosystem from a factory-owned lock in the gate store, mounted at `/tools` in G1's cell only** | Chosen. The gate image keeps only Python, the in-cell runner and the harness; tools are not importable by tests |
| | Keep the tools in the gate image | The image keeps growing per ecosystem; 0039's over-broad shadow list stays |

## Decision

1. **Key.** An environment is identified by (name, lock file SHA-256, gate image digest, builder version). The name is the
   repository, or `tools-<ecosystem>` for the factory's tools. It is stored under
   `.factory/environments/<key>/` with a record of its inputs, its digest, its size and its build time. The **digest** is
   a SHA-256 over the built tree: every path with its type, its executable bit and the SHA-256 of its content (or its
   link target). The digest is recomputed when Z1 first uses an environment in a session; a mismatch discards the cached
   copy, writes an `environment-cache-mismatch` event and rebuilds.
2. **Lock validation is G0's, before any fetch.** Z1 reads the lock itself (stdlib) and refuses, as G0 findings:
   - Python (`requirements.lock`): any line that is not `name==version` with at least one `--hash=sha256:`; any URL, path,
     option or `-r`/`-c` include; any name not on the repository's dependency allowlist.
   - npm (`package-lock.json`, lockfile version 3): any package whose `resolved` is not
     `https://registry.npmjs.org/<name>/-/<file>-<version>.tgz` for the name in its `node_modules/` key; any entry
     without `integrity`; an alias (a `name` that differs from the key); `link`, `git+`, `file:` and bundled entries; any
     entry with `hasInstallScript`; any name not on the allowlist; a `package.json` whose dependency set disagrees with
     the lock's root entry.
   A lock that fails never reaches the build cell. A lock that passes can still fail in the build (the registry's file
   does not match the hash): that is a result of a pseudo-gate named `environment`, which the merge function treats
   like any failed gate.
3. **Build.** Z1 writes the lock (and for npm the `package.json`, reduced to name, version and dependency sections) to an
   input directory, starts the build cell, and the in-cell builder (`env_build.py`, root, factory code from the image)
   runs the installer into the output mount, lists the installed top-level module names (0039's script, now per
   environment) and exits. Z1 then hashes the output, makes it read-only (0444 and 0555) and records it. The repository's
   `.npmrc`, `pip.conf`, `scripts` and every other file stay out.
4. **Use.** Gate cells mount the repository's environment at `/env` (and its `node_modules` at `/node_modules`, where
   Node's upward lookup from `/workspace` finds it for both module systems; `NODE_PATH` does not work for ES modules).
   Python gets `PYTHONPATH=/env/python`. The agent's cell gets the same two mounts, and the factory test command gets the
   same variables, so the agent's test runs and G2 import the same bytes. G1's cell also mounts the tool environment at
   `/tools`. The agent's cell never mounts `/tools` or the gate store.
5. **Shadow list.** `ShadowRules` takes the installed-module names from the repository's environment
   (`installed-modules.json` inside it). The gate image's list (0039) goes away with the image's virtual environment. A
   module named like another repository's dependency, or like a gate tool, is no longer refused.
6. **Where the bytes come from at L1, before P12.** Straight from `pypi.org` / `files.pythonhosted.org` and
   `registry.npmjs.org`, pinned by the lock's hashes, through the build cell's NAT egress. That is the weakest part of
   this record. What P12 must replace: the public registries with the factory's mirror; "the lock names it and the hash
   matches" with admission (release cooldown, name history and similarity checks, the advisory feed); the build cell's
   open egress with a route to the mirror only; and the hand-kept allowlist with the mirror's catalogue. The validation
   in point 2 and the no-script, wheels-only install stay.

## Consequences

- A lock change gives a new key, a build, and (0045) a different environment key on every result.
- The first gate run after a lock change pays the build. Build time, size and cache hits are M6.
- An environment is as reproducible as the installers: no `.pyc` files (`--no-compile`), no scripts. If two builds of one
  key give two digests the record says so and M6 reports it; the cached copy is what results are bound to.
- The gate image shrinks to the base, Python, the in-cell runner and the harness. Its digest still enters the key, so a
  base image change rebuilds every environment.
- The build cell has egress and runs `pip` and `npm` on a lock an agent may have written. Validation limits that input to
  registry names, versions and hashes; an installer bug reachable through those fields would run in a cell with egress
  and no secrets.
- The npm allowlist counts transitive packages too, so it is long for a real repository. That is P12's catalogue in
  embryo, not a format to keep.

## Re-evaluate when

P12 provides the mirror; a repository needs an sdist or an install script; environments get large enough that hashing
them per session or mounting them matters; a second operator needs to share a cache (the key and digest are the
manifest entry to share, as in the pipeline doc's "shared manifest, local bytes").
