# 0162 P2: G1 fails a change for findings its base does not have

Date: 2026-12-22
Capability: gates, G1
Slug: `p2-g1-compares-with-the-base`
Builds on: 0026 (G1's tools), 0033 and 0045 (keys)

## Status

Adopted for P2. Written before the change, after the unchanged gates had been tried on the repository (22 Dec 2026).

## Context

G1 runs format, lint and strict types over every source file and fails on any finding. On Markdown, an honest change of
one docstring failed with 428 findings, none of them its own; the output of the tools was cut at 20,000 bytes, so the real
number is higher. No change to an existing code base can pass until someone has cleaned all of it.

## Options considered

| Option | For | Against |
|---|---|---|
| Judge only the lines a patch touches | Simple | A changed signature breaks callers elsewhere, and those are the findings that matter |
| Judge only the files a patch touches | Simple | The same gap, and a touched file brings its old findings along |
| A baseline file in the repository | Common practice | The change could edit it, or it goes stale |
| **Run the same tools on the base and compare counts** | Z1 derives both sides; nothing to maintain | A second run of the tools; a finding can be swapped for an equal one |

## Decision

1. **What is compared.** Findings are counted by (file, code, message). A change fails when any count is higher than on its
   base. Line numbers are left out, since an honest edit moves them.
2. **Not summed.** Counts are compared one by one. Removing a finding in one place buys nothing in another, and a finding
   that moves to another file is new there.
3. **Format.** A file the base has unformatted is not judged on format. A file that is formatted on the base, or new, is.
4. **Never excused:** a tool that timed out, crashed or gave output that could not be read, and any finding not tied to a
   file of the base. If the base's own run has such a result, G1 gives no result, which blocks the merge.
5. **Output is not cut silently.** G1's steps get a bound of 2 MB. A step whose output is still cut gives a finding that is
   never excused, on either side.
6. **When it runs.** The base is judged only when the change has findings, and its result is kept by (base tree, gate
   set, environment), so a clean repository pays nothing.
7. The suppression budget stays as it is: it already counts against the base.

## Consequences

- For a repository with no findings the rule is the old rule.
- **Known gap, to be reported with M2:** in one file, a new finding passes if an equal one (same code, same message)
  goes away in the same change. The number of findings can't grow, but one can move within its file.
- An unformatted file stays unformatted. Nothing in the gate makes an old code base better.
- Corpus cases: a new finding hidden by removing an old one elsewhere; an old finding moved to another file; a new type error
  among 400 old ones; output past the bound.
- The in-cell runner takes the bound from the job, which changes the gate image and every environment's key.

## Re-evaluate when

- M2 shows a finding let through that a reviewer would not accept.
- A repository's findings are to go down over time: a budget that shrinks is a rule of its own.
