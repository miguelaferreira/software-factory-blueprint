# 0141 P12: the security fast path admits one version that an advisory names

Date: 2026-12-21
Capability: package admission: fast path (Z1)
Slug: `p12-the-security-fast-path`
Builds on: 0139, 0132 (metered calls); decision C of the pipeline design
Code (planned): `prototypes/p12-package-path/src/p12/{fastpath,archdiff,reviewer}.py`, `adapters/advisory_feed/osv/`

## Status

Adopted for P12. Whether the model review earns its place is M5's question.

## Context

The cooldown holds a security fix back with everything else. An attacker who can get past it by calling a release a
security fix has a way around the whole rule.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Who starts it | **Z1, from the advisory feed, for packages in a repository's lock** | Chosen |
| | An agent, with an advisory id | The agent's word, or a page's, becomes an input to admission |
| What it admits | **The exact version in the advisory's `fixed` field** | Chosen |
| | Any version from the fix up | Admits a malicious release published just after the real one |
| Check on the content | **A deterministic summary of the difference, then one tool-less model review** | Chosen, both measured apart |
| | A scanner | Out of scope |

## Decision

1. Input: an advisory that isn't a malware report, names a package a repository's lock holds at an affected version,
   and gives a fixed version. Nothing an agent sends reaches this code.
2. Z1 fetches both archives, unpacks them in memory with limits on size, count and path, and compares file by file.
   Nothing is executed.
3. **The summary**: files added, removed, changed; install scripts added; dependencies added; lines added that open
   connections or start processes; minified or binary files added; size.
4. **Stops without a model**: an install script added, a dependency added that isn't admitted, a binary added, a
   difference over the reviewer's limit (60,000 characters, guess). Code `fast-path-needs-operator`.
5. **The review**: one call, Sonnet 5.5, no tools, the summary and the difference as labelled untrusted text. The
   answer must match `{verdict: block | no_objection, code}` with codes from a fixed list. Anything else counts as `block`.
6. `no_objection` writes an `admitted` verdict that names the advisory, for that version and hash only. `block` puts the
   version in the operator's queue. The other rules of 0139 still apply; only `cooldown-active` is lifted.

## Consequences

- A false advisory, or a compromised maintainer who publishes the version an advisory names, is left to steps 4 and 5.
- A fix that isn't in the feed, or whose advisory gives no fixed version, waits out the cooldown.
- The reviewer reads hostile text. At worst it says `no_objection`, which admits one named version seven days early.

## Re-evaluate when

M5 shows that the review misses seeded changes that the summary doesn't stop, or that it blocks honest fixes often.
