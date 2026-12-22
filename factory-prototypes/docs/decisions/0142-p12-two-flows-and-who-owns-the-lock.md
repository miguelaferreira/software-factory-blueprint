# 0142 P12: two flows for a new dependency, and who owns the lock

Date: 2026-12-21
Capability: package requests from an agent cell
Slug: `p12-two-flows-and-who-owns-the-lock`
Builds on: 0044 (environments), 0138, 0139
Code (planned): `prototypes/p12-package-path/src/p12/{flow2,assemble}.py`, `src/p12/cell/factory_package.py`,
`shared/factory/{broker,orchestrator}.py`

## Status

Adopted for P12. Both flows are built, because M7 compares them.

## Context

**F1**: the agent runs the package manager against the mirror and commits the lock it wrote. **F2**: the agent sends a
typed request and Z1 does the rest. Three things were checked in cells before this record:

- **What an agent sees of a refusal under F1.** npm 10.9.9 prints the mirror's error text for a refused name, and prints
  an `npm-notice` header even when an install succeeds with an older version. pip 23.0.1 and 26.3.1 print
  neither: `No matching distribution found`.
- **A read-only mount that Z1 fills while the cell runs.** On both runtimes the cell sees new paths at once, also a
  path it had looked up and missed before. A directory that was replaced by another of the same name kept showing the
  old content.
- **npm** writes the public registry's address in the lock when the mirror's metadata names it, so a lock doesn't depend
  on the mirror's address.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| How the environment reaches a running cell | **The run's environment mounts are a copy that Z1 owns; Z1 adds the new packages' directories to it** | Chosen. No restart, no new settings. Only new names are added; a path is never replaced |
| | A new cell with the new environment | The agent loses its context or has to be resumed |
| | A second mount, or a link in the workspace | New search paths for two ecosystems, and the link is the agent's to change |
| Resolver in F2 | **The ecosystem's own, in a build cell with a route to the mirror only (0144)** | Chosen. No resolver on the operator's host and none written here |
| Who may ask | **Tasks of type `dependency-update`** | Chosen. The gate already lets only this type change a lock |
| Who owns the lock under F2 | **Z1** | Chosen |
| | The agent, checked by G0 | That is F1 |

## Decision

1. **F2's request** has an ecosystem, a name and a range, each checked against a pattern. It goes to the broker's
   existing `/v1/requests` endpoint as kind `package`, sent by a small command mounted read-only in the cell:
   `factory-package add <name> [range]`. Answers: `admitted` with the version; `refused` with a code and, where there is
   one, an alternative; `pending`.
2. Z1 then: applies the rules to the direct name; resolves in a build cell; checks every resolved entry's verdict;
   validates the lock as G0 does; builds the environment; adds its new package directories to the run's copy; answers.
3. If the new lock changes the version of a package the cell already has, the answer says it takes effect in the next
   cell, and the copy isn't touched.
4. **The lock and the dependency section of the manifest are Z1's output.** An agent's change to either is refused
   under F2 with `lock-edited-by-agent`, before any gate, and Z1 adds its own files to the candidate.
5. A `pending` request ends the task as parked. The agent is told to stop.
6. Package contents don't enter an agent's context through the factory: answers carry a name, a version and a code. A
   cell whose environment gained a package is marked tainted, because the agent can read the installed source.

## Consequences

- The run's copy is only what the agent works with. The gates use the environment built from the lock (0044), so a
  damaged copy can't produce a merge.
- F2 needs a build cell while an agent cell runs. 0144 makes the broker tell the two apart.
- F1 on Python has no way to show a refusal code. M7 will show what agents do with that.

## Re-evaluate when

M7 shows no difference in refused calls or turns between the flows, or an agent runtime offers typed tools of its own.
