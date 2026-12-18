# 0073 P10: what building it changed

Date: 2026-12-18
Capability: amendments to P10's records, found while building
Slug: `p10-what-building-changed`
Amends: `p10-source-catalogue-and-frozen-corpus`, `p10-inert-transforms-and-the-markdown-baseline`,
`p10-transform-sandbox-sandbox-exec`, `p10-questions-answers-and-grading`, `p10-metered-calls-from-a-host-process`

## Status

Adopted for P10. Written after the first nine records and while the code was built, before any page was fetched
and before any model call. The nine records are left as they were first written; this one says where the build
departs from them.

## Context

The first nine records were written before the code. Building against synthetic pages showed where they were
incomplete or would not work as written. None of these changes was made after seeing a real page or a model's
answer.

## Options considered

| Option | Verdict |
|---|---|
| **A new record that lists each departure and why** | Chosen. The records written before the code stay as evidence of what was decided before it |
| Edit the nine records in place | They were not yet committed, so the repository's rule would have allowed it, but a reader could then not tell what was decided before the code from what the code taught |
| Leave the records and let the code differ | The records would be wrong |

## Decision

1. **Source list (amends the catalogue record, point 1).** The list has 249 URLs on 72 hosts: reference 47,
   tutorial 38, API 41, man page 24, README 31, changelog 31, open web 37 (17 blog posts, 10 forum threads, 10
   issue threads). That is a quarter more than the 200 wanted, not 15%, because issue and forum URLs written from
   memory are the likeliest to fail.
2. **Screening before the draw (amends the catalogue record, point 7, and the questions record, point 1).** A page
   is usable for questions when its primary inert text passes M2's check, its all-text dump was produced, and the
   dump counts at most 100,000 tokens. Pages are screened by these three rules before the seeded draw, so the draw
   never needs a replacement. The reasons and counts of screened pages are stored with the plan. The pilot is 10 of
   the 100 pages, 4 of them from the raw-HTML 30, so it prices every step.
3. **A third stdlib variant (amends the transforms record, point 4).** `inert-stdlib-main` renders only the page's
   one `main`, `role="main"` or single `article` element when there is exactly one and it is not hidden, and the
   whole page otherwise. It gets M1, M2 and M6 only. The plain stdlib transform keeps navigation and footers, which
   the third-party extractor drops; without this variant the comparison could not tell "removes hidden content" from
   "removes navigation".
4. **Nesting deeper than 200 elements is dropped and counted (transforms record).** The stdlib tree stops at depth
   200. Text below that is not attached to a shallower element, because a hidden element down there would then
   surface as visible text. `too_deep_chars` is in each page's metadata and in M6.
5. **The yardstick for "kept" is one function for every transform (transforms record, point 7).** For each page,
   the visible `pre` blocks and table cells of at least three characters are taken from the page itself, and a
   block counts as kept when its first 200 characters, whitespace removed, are in the transform's text. It runs in
   the sandbox as its own job.
6. **Sandbox profile (amends the sandbox record, point 1).** Two additions were needed for the interpreter to
   start: file metadata under `/Users` and `/Volumes` is readable (paths can be resolved; no file can be read and no
   folder listed), and the two import roots are listable as literals, not readable as subpaths. So the worker can
   learn that a path exists and how large a file is, and can see the names in `factory-prototypes/` and `shared/`.
   The self-test's canary read and the home-folder listing still fail.
7. **The fetcher keeps only media-type characters of a `Content-Type` header (fetcher record).** The manifest is
   committed and read by people and by sessions; a header is the server's text.
8. **Answers from the Sonnet reader's extract (amends the questions record, point 3).** The first question of each
   page is also answered from Sonnet 5.5's extract, as level `R3s`, so M4 compares the two readers on answers and
   not only on cost. About 100 small calls.
9. **The agreement sample (amends the questions record, point 5).** The judge also grades a seeded sample of 90
   answers that the exact-string rule called correct. The rule's other verdicts turn on the answer's status
   (`not_in_content` against an answerable question, an answer to an unanswerable one), where a judge that never
   sees the page has nothing to add.
10. **In-flight calls (amends the metered-calls record, point 4).** 4 in the run, with the soft stop $2.00 under
    the cap; 2 in the pilot, with the soft stop $1.00 under its $3 cap. A $2 margin under a $3 cap would have ended
    the pilot at $1.
11. **Adapters are checked by P10's own unit suite.** `tests/test_factory.py` keeps a table of adapter kinds that
    P18 edits. P10's two new kinds (`adapters/html_text`, `adapters/parser_sandbox`) are checked against their
    interfaces and their records by `prototypes/p10-token-economics/tests/test_unit_transforms.py`. After both
    branches are merged the two kinds belong in the shared table.
12. **`src/` is put on the import path by P10's `conftest.py` and by the make targets**, not by the `pythonpath`
    line of `pyproject.toml`, which P18 edits.

## Consequences

- The worker under the sandbox can list two folders of this repository and stat any path. Neither exposes file
  contents; both are more than the first record allowed, and the deny-by-default profile would close them.
- `R3s` adds a level to M3 and M5 with a third of the questions; its intervals are wider.
- The `make test` suite does not see P10's adapters until point 11 is done at merge.

## Re-evaluate when

P10 and P18 are both merged (points 11 and 12, and the renumbering); the sandbox profile is tightened to
deny-by-default (point 6).
