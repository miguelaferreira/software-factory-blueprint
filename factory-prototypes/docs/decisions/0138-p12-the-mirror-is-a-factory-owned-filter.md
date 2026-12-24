# 0138 P12: the registry mirror is a factory-owned filter in the broker

Date: 2026-12-21
Capability: registry mirror (Z1)
Slug: `p12-the-mirror-is-a-factory-owned-filter`
Builds on: 0130 (one-hop fetcher), 0009 (broker)
Code: `prototypes/p12-package-path/bench/` (the bypass bench, run before this decision); planned:
`src/p12/{mirror,catalogue,upstream}.py`, `adapters/registry/`

## Status

Adopted for P12. The bench ran first, in a cell; the mirror is written after this record.

## Context

The mirror has to hold the admission rules for every way a version can be asked for. The bench asks for a version two
days old, with a cooldown of seven days, in each of those ways, against a local test registry.

`young` means the young version was installed. `-` means the client has no such case.

| Control | range | exact | strict lock | loose lock | archive address |
|---|---|---|---|---|---|
| npm 12.2.3, `min-release-age` | older version | refused | **young** | **young** | **young** (npm 12 refuses all such addresses by default; allowed for this row) |
| pnpm 12.29.0, `minimumReleaseAge` | older version | refused | refused | refused | refused |
| uv 0.13.15, `exclude-newer` | older version | refused | **young** | older version | **young** |
| pip 26.3.1, `uploaded-prior-to` | older version | refused | refused | - | **young** |
| npm 10.9.9 (cell and gate images), same setting | **young** | **young** | **young** | **young** | **young** |
| pip 23.0.1 (cell and gate images), same setting | **young** | **young** | **young** | - | **young** |
| verdaccio 7.2.0 with its package filter 13.3.1 | older version | refused | refused | refused | refused |
| the same, with the archive cached before the filter was on | older version | refused | **young** | **young** | **young** |

With no setting every client installs the young version in every case. The two package managers in the factory's images
are too old for the setting and ignore it without a message. The product sends an invented name to its upstream.

## Options considered

| Option | Verdict |
|---|---|
| **A factory-owned filter behind the broker's existing `/npm/` and `/pypi/` prefixes, stdlib Python** | Chosen. Checks metadata and archives by one verdict, both ecosystems, and answers for names it doesn't know without asking anyone |
| The existing product with its cooldown filter | Good at ranges and, with an empty store, at locks. But the filter acts on metadata; an archive it already holds is served; it covers npm only; it asks its upstream for any name; it has no place for name history, similarity, approval or a reason code |
| The product behind the broker, with the factory's rules in a plugin | The plugin interface sees metadata only, so archives need the broker's check anyway, and PyPI needs a second product |
| Client settings only | A lock file or an address goes past three of the four current clients, and past both clients in the images |

## Decision

1. The mirror is a component in Z1 that the broker calls for `GET /npm/…` and `GET /pypi/…`. Cells keep their settings.
2. **One verdict, two places.** Every version has a verdict (0139). Metadata leaves non-admitted versions out. An
   archive request looks its version up again and is refused with the same code when the verdict isn't `admitted`, or
   when the bytes don't match the hash the verdict names.
3. **The catalogue** is the store of verdicts: ecosystem, name, version, archive hash, verdict, code, facts, rule
   version, time. A verdict is current when it was made under the rules in force and nothing has withdrawn it. A refusal
   that time can lift (cooldown) is computed again on the next request.
4. **Clock, cooldown and rules are inputs.** The live service, M4's replay at past dates and the tests use one class.
5. **Upstream** is an interface: package metadata by name, and an archive by name and version. The live one goes to
   `registry.npmjs.org`, `pypi.org` and `files.pythonhosted.org` only. It uses P11's host list, address vetting and
   single timer through its one-hop fetcher. If the fetcher's size or content limits don't fit, they become
   parameters, not a second fetcher.
6. The registry's own formats live in `adapters/registry/{npm,pypi}`.

## Consequences

- The factory owns code that parses registry documents. They are remote content: size-limited, read as data, and only
  known fields are passed on.
- The mirror is on the path of every install. Its latency is part of M10.
- npm's metadata documents can exceed 20 MB. They're read in Z1, where the fetcher's sandbox ends.

## Re-evaluate when

An existing mirror applies its rules to cached archives, covers both ecosystems and reports a reason; or a second
operator needs a shared one.
