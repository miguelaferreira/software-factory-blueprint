# 0145 P12: G0 checks a lock against the catalogue

Date: 2026-12-21
Capability: admission gate G0, dependencies
Slug: `p12-g0-asks-the-catalogue`
Builds on: 0044 point 2, 0138, 0139
Code (planned): `prototypes/p14-gate-core/src/p14/{g0,pipeline}.py`, `adapters/environment/*/adapter.py`,
`prototypes/p12-package-path/src/p12/catalogue.py`

## Status

Adopted for P12.

## Context

G0 compares names with a list an operator keeps by hand in the gate store. It has no versions and no hashes, and it says
yes to a version that was withdrawn yesterday.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| What G0 asks | **A verdict for each entry: name, version and hash** | Chosen |
| | Names only, from the catalogue | A right name with another archive's hash passes |
| When there is no verdict | **Refuse: `not-in-catalog`** | Chosen. A lock that never went through the mirror has none |
| | Ask the mirror from inside the gate | A gate that depends on the network, and a gate result that depends on when it ran |
| The hand-kept list | **Stays in the store's format, unused when a catalogue is given** | Chosen. Removing the field is a policy change that P18 has to confirm |

## Decision

1. The pipeline gets the catalogue as a parameter. With one, G0 doesn't read a repository's allowlist, neither for the
   lock nor for names in the manifest.
2. For each lock entry G0 looks up (ecosystem, name, version, hash). It refuses with the verdict's own code when it is
   refused or withdrawn, with `not-in-catalog` when there is none, and with `lock-hash-not-admitted` when the version is
   admitted with another hash.
3. The lookup is made on every gate run and again at merge, and reads local state only. A version withdrawn between two
   runs fails the second.
4. The lock's form is still validated first, as in 0044.
5. An evidence record names the catalogue's state (a hash over the verdicts used).

## Consequences

- A gate's answer can change with no change to the candidate. That is wanted for a withdrawal. It means a cached result
  must not outlive the verdicts it used, so the check runs even when the environment is cached.
- Sessions without a mirror (the unit suites of P14, P15 and P18) keep the list.

## Re-evaluate when

P13 shares verdicts between operators, or P18 confirms a policy without the list.
