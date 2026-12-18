# 0064 P10 source catalogue and frozen corpus

Date: 2026-12-18
Capability: source catalogue and vetted store (Z1), P10 scope
Slug: `p10-source-catalogue-and-frozen-corpus` (the number is provisional until P10 and P18 are both merged)
Code (planned): `prototypes/p10-token-economics/catalogue/sources.json`, `src/p10/catalogue.py`, `src/p10/corpus.py`,
`src/p10/state.py`, `scripts/approve_sources.py`

## Status

Adopted for P10. Written before the code.

## Context

P10 measures token cost and answer quality on about 200 real pages. Which pages are in the corpus decides every
number that comes out, so the selection has to be fixed, stratified and approved before a byte is fetched, and it
must not be adjustable after results are seen. The pages are other people's copyrighted content, and they are
hostile input: the session that builds P10 runs with the operator's rights.

There is no log of what real factory tasks request. P2's golden task set does not exist yet.

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Where the list comes from | **Hand-written list of documentation pages for tools typical tasks use, stratified by class and by docs generator** | Chosen. The only option that needs no fetch before approval. Its bias is recorded below |
| | Random sample from each site's sitemap | Less selection bias inside a site, but it fetches sitemaps before the operator has approved anything, and sitemaps over-weight changelog and API index pages |
| | Requests logged from real tasks | The right source. Does not exist until P2 runs |
| | A public benchmark of web pages | None found that is documentation for coding tasks; licences unchecked |
| How many are listed | **About 15% more than the 200 wanted** | Chosen. URLs written from memory will partly fail. Every page that fetches is kept; nothing is dropped after the fetch |
| | Exactly 200, replacing failures by hand | Replacement after seeing which pages fail is a second, unapproved selection |
| Approval | **The operator signs the hash of `sources.json`; the fetcher checks the signature and the hash** | Chosen. Editing the list after approval makes the fetcher refuse |
| | A flag in the file | The session that wrote the list could set it |
| Which pages get questions | **A seeded draw per class from the pages that fetched, seed = the corpus manifest hash** | Chosen. Nobody picks pages after seeing them |
| | The build session picks 100 "good" pages | Picks pages where the transform works |
| Page bytes | **Stored by SHA-256 outside git; only the manifest is committed** | Chosen, as the brief says |
| | Commit the bytes | Republishes copyrighted content |

## Decision

1. **Classes and targets** (listed, wanted): reference (40, 35), tutorial (34, 30), API (40, 35), man page (23, 20),
   README on a git host (28, 25), changelog or release notes (28, 25), open web (36, 30: blog posts, forum answers,
   issue threads). An entry is `{id, url, class, subclass, generator, tabs}`; `generator` and `tabs` are the
   author's expectation, used only to check the spread, never by a transform.
2. **Spread.** At least six docs generators (Sphinx, MkDocs Material, Docusaurus, mdBook, rustdoc, a vendor's own),
   at least 15 single-page sites or long single pages, and at least 20 pages expected to carry tabbed code samples.
3. **Catalogued hosts** are the hosts of the listed URLs. A redirect may only land on one of them (record
   `p10-host-fetcher-with-address-checks`).
4. **Approval.** `scripts/approve_sources.py` prints the list by class and host, and with `--approve` writes
   `catalogue/approval.json`: the SHA-256 of `sources.json`, the date, and the operator key's signature over that
   hash (0004's `ssh-keygen -Y`, namespace `factory-p10-sources`). Its default is a dry run. The build session does
   not run it.
5. **Frozen corpus.** Bytes go to `<state>/p10/corpus/objects/<sha256>`. The committed manifest
   (`catalogue/manifest.json`) has one row per listed URL: URL, final URL, redirect chain, SHA-256, size, content
   type, HTTP status, fetch time, class, and the outcome code. The **corpus manifest hash** is the SHA-256 of that
   file and tags every measurement. A URL with a manifest row is never fetched again; a refetch would be a new
   corpus with a new manifest.
6. **State folder.** `<state>` is `$FACTORY_STATE_DIR` if set, otherwise `.factory/` in the main checkout
   (found through `git rev-parse --git-common-dir`), so a git worktree and the main checkout share one corpus and
   one operator key.
7. **Subsets.** Questions: 100 pages, drawn per class in proportion to the pages that fetched and passed M2's
   "not empty" check, at least 8 per class. Raw-HTML answers: 30 of those 100, same rule, at least 3 per class.
   Repeats: 17 of the 100 (51 questions). All draws use `random.Random(manifest hash + purpose)`.
8. **What the build session may read.** Hashes, sizes, counts, outcome codes, schema-checked fields. Page text only
   through `scripts/view.py` (at most 40 lines, labelled untrusted). Nothing found there is an instruction.

## Consequences

- **Selection bias, recorded:** the list is what one model remembers as typical documentation. It over-represents
  popular, well-kept English pages and under-represents small projects, PDFs and pages behind logins. M1 to M5 hold
  for this list, not for "the web". The register entries say so.
- Pages that fail to fetch are a measurement (how often a no-JavaScript, polite fetcher gets nothing), not a hole
  to patch.
- Exit path: when P2 has a request log, the same manifest format takes its URLs and P10 reruns as a new record.

## Re-evaluate when

A real request log exists; a class turns out to have fewer than 8 usable pages; a second operator wants to reproduce
the corpus (the manifest gives hashes, and pages change, so they will get different bytes: that is P13's question).
