# 0056 Hardening from review round 1: interpreters, mounts, build cell network, allowlist wildcards

Date: 2026-12-18
Capability: dependency environments, gate cells, test command (Z1)
Builds on: 0044 (dependency environments), 0043 (TypeScript on Node)
Code (planned): `adapters/environment/{node_npm,python_pip}/adapter.py`, `adapters/test_runner/*/adapter.py`,
`adapters/mutation/typescript_tokens/adapter.py`, `adapters/static_analysis/*/adapter.py`,
`prototypes/p15-test-integrity/src/p15/{envs,suite}.py`, `shared/factory/test_command.py`

## Status

Adopted for P15 (review round 1, T5). Written before the code.

## Context

The review of P15 found four smaller holes, each a way for code the factory does not control to reach further than
0044 and 0043 meant: a dependency's executable standing in for an interpreter, a link in a built environment pointing a
bind mount at the host, a build cell with the host's network reach, and an allowlist wildcard wider than it reads.

## Decision

1. **Interpreters by absolute path; the environment's executables last.** Node's environment put
   `/env/node/node_modules/.bin` first on the test `PATH`. A dependency that declares an executable named `node`, `sh`
   or `python3` would then replace the interpreter, for G2 and for the agent's test command. The runners, the mutant
   check and the static-analysis steps now start `/usr/local/bin/node` and `/usr/bin/python3` by absolute path (the
   gate and agent images share a base, so the paths are the same in both), and an environment's `.bin` directory goes
   after the system directories on `PATH`. A unit test checks that no argv the factory builds starts with a bare
   interpreter name.
2. **An environment mount must be a real directory all the way down.** `mounts()` checked `(root / inside).is_dir()`,
   which follows symbolic links, and the bind mount's source is resolved on the host. An environment's contents come
   from a build cell, so a link in them could point a mount anywhere on the host. Now every component from the
   environment store's root (Z1's own directory, resolved once) down to the mount source must be a directory and not a
   link, checked with `lstat`; otherwise the environment is refused (`environment-mount-not-a-directory`) and the gate
   gives no result.
3. **The build cell's network: recorded as a gap for P12.** On Apple container a build cell uses the runtime's default
   network, which is outside the cell range the host firewall covers, so it can reach the operator's local network and
   host services. Nothing fetched runs there: install scripts are refused (0044), npm runs with `--ignore-scripts`, pip
   installs wheels only. An installer bug, or a malicious archive that exploits the installer, would run with that reach.
   The fixes are an allowlisting forwarding proxy for the registry hosts, or the broker of P12, which already mediates
   the agent cell's egress. Neither is built here: both are a component of their own, and P12 is where the broker
   becomes the only path out. Until then, the operator is told (in the README) that build cells have the host's
   network reach.
4. **Allowlist wildcards are whole scopes only.** `foo*` allowed `foo-evil`. A wildcard entry must now be exactly
   `@scope/*`, which matches names under that scope and nothing else; any other entry containing `*` is refused when
   the gate store is loaded (`allowlist-entry-not-valid`).

## Options considered

| Item | Rejected | Why |
|---|---|---|
| 1 | Keep `.bin` on `PATH` but refuse packages that declare those names | A list of names never ends (`env`, `bash`, `tsx`); absolute paths end it |
| 2 | Resolve the source and check it is still inside the store | A link to another environment inside the store would pass; `lstat` on each component does not |
| 3 | Build cells on the guarded cell network with the registry hosts allowed by the guard | The guard filters by address; registry hosts are CDNs whose addresses change. A name-based proxy is the right tool, and it is P12's |
| 4 | Keep prefix wildcards and document them | The allowlist is a security control; a rule nobody remembers is not one |

## Consequences

- Gate-set version changes (adapters and gate store).
- Item 3 stays open until P12.

## Re-evaluate when

P12 builds the broker (item 3); a gate or agent image moves an interpreter (item 1); a registry needs prefix wildcards
inside a scope (item 4).
