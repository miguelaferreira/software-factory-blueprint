# 0147 P12: what building the mirror changed

Date: 2026-12-22
Capability: registry mirror, build cells, G0
Slug: `p12-what-building-the-mirror-changed`
Builds on: 0138, 0139, 0144, 0145
Code: `prototypes/p12-package-path/src/p12/{mirror,rules,catalogue,names,upstream,route,edge,gatecheck,service}.py`,
`adapters/registry/npm`, `adapters/registry/pypi`, `shared/factory/broker.py`, `prototypes/p14-gate-core/src/p14/store.py`

## Status

Adopted for P12. Adds to 0138, 0139, 0144 and 0145; none of their decisions is reversed.

## Context

The mirror, the build cells' edge and G0's lookup are built. Five things came up that the earlier records don't settle.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Which archives of a version have a verdict | **All that the registry describes, with the version's own verdict** | Chosen. An honest Python lock lists every file of a version: the fixture's PyYAML pin has 53 hashes |
| | Only those built for the cell | G0 would refuse that honest lock |
| A script the archive has and the registry's document doesn't mention | **Look inside the archive before serving it, and withdraw the version** | Chosen. The two come from different places and can disagree |
| | Trust the document | A publisher can leave the script out of it |
| P12's code and the gate set | **The mirror's code and its rules file are part of the gate-set version** | Chosen. G0 takes their verdicts, so a change to a rule has to be confirmed like any other gate change (0094) |
| | Outside it | A cooldown of zero days would need nobody's confirmation |
| How the broker knows a build cell's network | **Only the package route knows it** | Chosen. The gateway shares the run registry, and would have admitted a build cell registered there |

## Decision

1. The catalogue holds the version's verdict for each of its archives. The mirror still serves only the ones built for
   the cell's platform.
2. npm archives are read in memory before they are served: an install script, or a build file at the top, that the
   document didn't mention gives `install-script` and withdraws the version.
3. `p12/*.py`, `rules.json` and the registry adapters are runner files.
4. Codes added to 0139's list, none of them an admission rule: `name-not-valid`, `version-not-found`,
   `archive-hash-mismatch`, `registry-unavailable`. The last one tells the asker that it isn't a refusal.
5. Free text from a registry (summaries, deprecation messages, reasons for a yank) is not passed on.
6. A session's mirror knows the names in that session's own locks. Only P12's runs need the full name lists.
7. A package's age counts from the oldest release the registry serves now, so a name that was removed and registered
   again starts at zero.

## Consequences

- The podman adapter no longer sets a search domain on a cell without a resolver: Podman 6.2.1 refuses to start one.
- Every session that builds an environment fetches from the public registries on the operator's host, through P11's
  fetcher. A host firewall that asks per program has to allow that interpreter to reach the three registry hosts.
- A measurement script in `p12/` changes the gate-set version, as P15's already do.

## Re-evaluate when

A registry signs the manifest together with the archive, or the gate set is split into parts that are confirmed apart.
