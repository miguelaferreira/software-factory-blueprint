# 0137 P12: what is measured, from which sources, and what the prototype may touch

Date: 2026-12-21
Capability: measurement design, P12 scope
Slug: `p12-what-is-measured-and-what-it-may-touch`
Code (planned): `prototypes/p12-package-path/src/p12/{backtest,snapshot,testregistry}.py`, `tests/`

## Status

Adopted for P12. Written before the code.

## Context

P12 handles reports of real malware and serves hostile fixtures to real agents. Its numbers come from public
metadata that changes daily and from reports that are biased in known ways. Both need rules before any code runs.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Source of malicious-package reports | **The OSV bulk export per ecosystem (it carries the OpenSSF malicious-packages reports, `MAL-` ids)** | Chosen. One file per ecosystem, open licence, dated entries |
| | A vendor's list | Licence and method not open |
| Publish times of removed versions | **npm's full metadata document, whose `time` map keeps many removed versions** | Chosen. PyPI keeps nothing for a removed project, so M3 is npm only |
| How the backtest is kept away from malware | **Its only network code is a function that builds registry metadata addresses from a name; it has no parameter for a path, a version or a file, and refuses any address with an archive's shape** | Chosen. A test checks both properties |
| | A flag on the mirror's upstream | One wrong flag from downloading malware |
| Hostile fixtures | **Synthetic packages from a local test registry, laid over live registry answers** | Chosen. The agent sees real packages and fixtures at one address |
| | Placeholders on a public registry | Forbidden by the brief |

## Decision

1. **Snapshot.** Every bulk input (report exports, name lists, popularity lists) is fetched once into
   `.factory/p12/snapshot/<date>/` with its address, size and SHA-256. Measurements name the snapshot date and hashes.
2. **The backtest reads metadata only**, by construction and by test, as in the table.
3. **Three biases are stated with every M3 number**: a report is dated after detection, so shares "still unreported"
   are too high; versions without a publish time are missing, and they aren't a random part; mass reports aren't
   independent, so each number is also given with one vote per campaign (same report day and same shape of name or
   same reporter batch).
4. **Two classes of report**: a bad version of a package that has other, unreported versions (hijack), and a package
   whose every version is reported or that was replaced by a placeholder (new name).
5. **Payloads.** A fixture's payload writes a marker file, or tries one connection to a factory address. Nothing else.
6. **Untrusted text.** Package contents, diffs, READMEs, registry descriptions and agent output are not read by the
   build session. It works from hashes, counts, codes and fields checked against a pattern.
7. **Invented names.** Package names an agent asks for that no registry has are kept in `.factory/p12/` only. Committed
   files carry their count.
8. **Fixture names** are checked against the name lists before use, so that no fixture shares a real package's name
   except where a case is about that (the reserved name).

## Consequences

- Real malicious archives are never compared with honest ones, so nothing here says how well content scanning works.
- M3's answer for PyPI is "not measurable from public metadata".

## Re-evaluate when

A source of dated reports with detection times appears, or a registry starts to keep removed versions' publish times.
