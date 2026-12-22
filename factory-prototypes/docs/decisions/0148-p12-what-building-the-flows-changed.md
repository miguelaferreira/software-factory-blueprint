# 0148 P12: what building the flows and the measurements changed

Date: 2026-12-22
Capability: registry mirror, package request, G0, G1's type check, backtest
Slug: `p12-what-building-the-flows-changed`
Builds on: 0138, 0140, 0141, 0142, 0145, 0147
Code: `prototypes/p12-package-path/src/p12/{lists,feed,backtest,flow2,assemble,approvals,fastpath,lab,corpus}.py`,
`adapters/advisory_feed`, `adapters/static_analysis/python_ruff_mypy/adapter.py`, `shared/factory/orchestrator.py`

## Status

Adopted for P12. Adds to the records above; none of their decisions is reversed.

## Context

Both flows, the fast path, the corpus and the measurement scripts are built. Running a scripted agent through real cells
and gates brought up the points below.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Where the full npm name list comes from | **A package on the registry that carries every name** | Chosen. It comes from a host that is already allowed. A name younger than the copy is refused, which the name-history rule would do too |
| | The registry's replication feed | A fourth host, and a much longer first download |
| How G1's Python type check finds the repository's packages | **`MYPYPATH`, with errors inside them silenced** | Chosen. The checker reads them and runs none of their code |
| | `PYTHONPATH` | A package's `sitecustomize.py` would run inside the gate |
| | As it was | It never saw them: no Python change that imports a dependency could pass G1 |
| How the backtest is kept from requesting an archive | **The one form of address it may use, matched in full** | Chosen. Tests give it hostile names and check that its one request can only be a metadata address |
| | A list of endings that mean an archive | It stopped a harmless name with `.tar` in it, and a list can miss an ending |
| Where the measurement scripts live | **`measure/`, outside `src/p12/`** | Chosen. What is in `src/p12/` is part of the gate-set version (0147 point 3) |

## Decision

1. The name lists are refreshed from the three registry hosts only.
2. A mirror that serves live names doesn't start without the feed's malware reports. Marks are loaded from a file made
   from the feed's export, so a reported version is never downloaded, for a measurement or for an agent.
3. Under F1 the operator's approval (rule 10) is asked for at the change: Z1 compares the lock with the base's. The mirror
   can't ask earlier, because a package manager's requests don't say which name was meant and which came along.
4. Under F1 a held-back version is not a refusal the package manager reports. The mirror adds a notice to the metadata
   answer, marks that answer as not to be cached (npm shows the notice of an uncached answer only), and logs the code.
   npm prints the notice. pip has no such channel: the agent reads "no matching distribution".
5. Cells turn npm's update check off. It asked the registry for npm itself, which no task needs, and its refusal was the
   one code the agent saw.
6. A typed request adds the package to the running cell's copy as well as to the lock. A version that differs from the one
   the cell already has takes effect in the next cell; the answer says so.
7. The build-cell probe judges by answers, not by open ports. The host firewall opens the model gateway's port to every
   cell network. The gateway takes a build cell's connection and refuses the request, since it doesn't know the network.

## Consequences

- P12's mirror doesn't serve pnpm. The metadata keeps the public archive address, which npm rewrites to the mirror and
  pnpm doesn't, so pnpm fails for lack of a route. It fails safe; serving it needs the mirror to write its own address.
- G3 refuses a Python file that only imports a package and returns its result in one line: one of three changed lines can
  be mutated, and the floor is half (0055). Thin wrappers are what "use this package" produces, so real tasks can meet it.
- G1's adapter is part of the gate set, so P14's and P15's container suites were run again with it.
- The name-history rule can't tell a removed and re-registered name from a new one, and the name list's age bounds how
  soon a new honest name can be asked for.

## Re-evaluate when

A package manager shows a registry's refusal code by itself, or a repository needs pnpm.
