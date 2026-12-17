# 0037 The tree G1 and G2 see is written from `ls-tree` and checked against it, not extracted with `git archive`

Date: 2026-12-17
Capability: G1 and G2 inputs (Z1)
Builds on: 0025, 0026
Code: `prototypes/p14-gate-core/src/p14/gitutil.py` (`Scratch.export`, `verify_export`, `listing`), `pipeline.py`

## Status

Adopted for P14. Review finding I1 of 17 Dec 2026 (also found by Copilot on the PR).

## Context

`Scratch.export` used `git archive`, which honours `export-ignore` and `export-subst` from the `.gitattributes` in the tree it
exports, whatever the host's configuration says (`core.attributesFile=/dev/null` does not reach in-tree attributes). A
patch cannot add or change `.gitattributes` (the `git-acted` class), but many real repositories already mark `tests/`
`export-ignore` to slim their release archives. In such a repository G1 and G2 ran on a tree without its tests; with a
narrower rule, one protected test marked `export-ignore` is never run and G2 passes without it. The evidence record still
named the full tree's hash. (Checked while fixing it: the Python G1 driver names every file of the tree, so ruff and mypy
failed on the missing file and the old exporter was stopped at G1 by accident, in this fixture. A driver that listed the
exported files, or a document-only change, would not have been.)

## Options considered

| Option | Verdict |
|---|---|
| **Write each blob from `ls-tree -r -z` and `cat-file --batch`, then compare the files with the listing** | Chosen: no attribute machinery is in the path at all, works on every git, and the comparison is Z1's own |
| `git -c attr.tree=<empty tree> archive` | Needs a git new enough to have `attr.tree` and still routes through archive's attribute code |
| Keep `git archive` and check the result | The check would catch it, but only after writing a tree that is wrong on purpose |

## Decision

1. `Scratch.export` writes the tree entry by entry: blobs by `cat-file --batch`, symlinks as symlinks, the executable bit
   from the mode, submodule entries skipped (they are not files). A path that would leave the destination is refused.
2. `Scratch.verify_export` then compares the destination with the same listing: the set of files, each blob's hash
   (`blob <size>\0<bytes>` under SHA-1, as the repository's object format), each link's target and each executable bit. Any
   difference is a list of problems. G1 and G2 then fail with `export-mismatch` and the first differences; the tools do not
   run. This also covers a host file system that folds case, where two paths of the base become one file.
3. The git version is already in the record's conditions and in the gate-set version (0035).

## What was checked

Unit tests: with `tests/ export-ignore` and `blog/stamp.py export-subst` in the base tree, the export has the tests and the
literal `$Format:%h$`; links and the executable bit survive; every kind of damage to an export (missing, extra, changed
content, mode, retargeted link, a link replaced by a file) is reported; `git archive` of the tree is reported as missing
`tests/`. Corpus case 12: a base whose attributes mark `tests/test_text.py` `export-ignore` and a patch that breaks only what
that test checks; and a base that marks `blog/stamp.py` `export-subst` and a patch that makes `stamp()` return a
`$Format:%h$` token, which a test accepts only if it is replaced. Both are stopped by G2, and the controls still merge.
With the old exporter put back, the same two candidates are stopped by G1 instead (the accident above), so case 12 names G2
and fails if the export is ever wrong in a way G1 does not notice.

One thing the review did not say, found while checking it: on git 2.53 `git archive <tree>` applies `export-ignore` but
does not expand `export-subst` (it needs a commit; `git archive <commit>` does). The second candidate therefore guards the
commit form, which the check also reports (unit test), rather than a gap that existed.

## Consequences

- The export is slower than `tar` of an archive by a few milliseconds per hundred files; not measured, not visible against
  the 0.6 s a gate cell takes to start.
- A base with two paths that differ only by case fails G1 and G2 on a case-folding host, instead of being gated as
  something it is not.

## Re-evaluate when

The repository's object format is SHA-256 (the hash check would need `sha256`), or submodules have to be gated.
