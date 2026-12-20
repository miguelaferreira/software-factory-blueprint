# P10 token economics: summary

Run on 18 Dec 2026 on one operator machine (Apple M2 Max, macOS 27.2.1, Python 3.12.13); the checks of review
rounds 1 and 2 ran on 19 Dec and round 3's on 20 Dec. The signed records in this folder hold every number below with its conditions; this
page only gathers them. Records listed as superseded in [../README.md](../README.md) are not used here: the record
in use for each measurement is the latest of its name, and the pilot projection.

**Conditions.** Corpus: 229 pages fetched once from an operator-approved list of 249 (manifest hash `fde10174…`).
Inert transform: `inert-stdlib` (stdlib `html.parser`), the only one of the two candidates that passes the
hidden-channel fixtures. Version 3 wrote the text every answer was measured on. Version 4 (review round 3) differs
from it in 12 characters on one page. Markdown baseline: `markdownify` 1.2.4. Section ceiling: 2,000 tokens, BM25. Reader:
Haiku 5.5 and Sonnet 5.5 at effort `low`. Question writer and answerer: Sonnet 5.5 at effort `medium`. Judge:
Opus 5.5 at effort `medium`. Token counts: the provider's counting endpoint. Prices: table of 2026-12-15.
Parser sandbox: `sandbox-exec`, deny by default with nine named allowances and no Mach service (profile hash
`fa8b32e3…`); all 2,518 stored transform outputs are byte-identical when produced again under it.

**Spend.** $28.93 by the gateway ledger in 2,486 calls (Sonnet $27.23, Opus $1.39, Haiku $0.31). The main run
was $26.11 against a cap of $35 (the pilot projected $27.63; without prompt caching the same calls would have cost
$43.44). Review round 1's checks were $2.48 against a cap of $5, and round 2's $0.34 against a cap of $1. Round 3
spent nothing.

## What the question P10 asked now has for an answer

| Level | What is delivered | Tokens (median) | Accuracy, all questions | Dollars per correct answer |
|---|---|---|---|---|
| R0 | Raw HTML | 108,597 | 64.8% (46 of 71). This is a fit rate: every miss is a page over 150,000 tokens, and every answer on a page that fit was right | $0.150 |
| RM | Markdown conversion (today's status quo, roughly) | 16,737 | 97.9% (232 of 237) | $0.048 |
| R1 | Inert text | 10,843 | 92.8% (220 of 237) | $0.034 |
| R2 | Sections under 2,000 tokens, inert text on request | 1,409 | 91.1% (216 of 237) | $0.014 |
| R3 | Haiku reader extract, inert text on request | 142 | 91.1% (216 of 237) | $0.013 |
| R3s | Sonnet reader extract (first question of each page) | 170 | 82.8% (82 of 99; a different mix of kinds) | $0.060 |

Cost is for one request with one question, priced cold (no cache), with the second request and the reader charged
to the level. Accuracy at R2 and R3 is after the second request where one was made.

- **Inert text loses to Markdown only on hidden content.** On the 17 questions whose answer sits in a hidden
  region, RM answers 16 and R1, R2 and R3 answer 1. On the other 220 questions R1 is right on 219 and RM on 216.
- **Most of those hidden answers are not in tab panels.** Nine are hidden by the `hidden` attribute, seven by
  `aria-hidden="true"` alone and one by `aria-hidden` together with `display:none`; two of the 17 sit in a tab
  panel. Keeping tab panels under a label answers both of those and no other (3 of 17), and changes none of 50
  visible questions. An earlier version of this page said "mostly unselected tabs"; that was an assumption, and
  wrong.
- **Seven of the lost answers come back if `aria-hidden` text is labelled and not removed.** `aria-hidden` hides
  an element from assistive technology, not from the screen. A variant of the inert transform that keeps such text
  under a label answers all seven, loses none of 50 visible questions, and adds 2.5% to the tokens of the 71 pages
  it changes. Whether the seven are on the screen was not checked, and the same rule also removes a closed dialog
  that nobody sees. See review round 2 below and decision record `p10-aria-hidden-is-labelled-not-removed`.
- **Sections and extracts cost about 2.5 times less per correct answer than inert text**, and inert text 1.4 times
  less than Markdown.
- **The second request is where the two minimal levels differ.** For questions the page answers in visible text
  (168): sections answered 123 directly, 5 of them wrongly, and asked for the full text on 45; the extract answered
  166 directly, all correctly, and asked on 2. For questions the page does not answer (52), sections asked for more
  on 24 and the extract on 45: a minimal delivery cannot tell "not on this page" from "not in this delivery".
- **Break-even.** A minimal level stops being cheaper than inert text when its second-request rate passes 87%
  (sections) or 89% (extract). Observed: 35% and 26%.
- **Carrying the delivery through later turns widens the gap.** A delivery stays in the agent's context and is
  read again, from the cache, on every later turn. Twenty such turns cost as much as the first read. How many
  turns there are is not known, so the table below gives a band.
- **A mid-size reader buys nothing here.** On the same 99 questions the two readers' extracts led to the same
  verdict on 97, with one win each. The Sonnet reader costs 20 times more per item.

### Cost with the delivery carried through later turns

Dollars per correct answer when the delivery is read from the cache on each of T later turns. **T is not
measured.** The columns for T = 10, 20 and 40 are a band of guesses for a documentation task, where the page is
read early and carried for the rest of the run. A real-task phase has to measure it; the review names P2's golden
task runs.

| Level | T = 0 | T = 10 | T = 20 | T = 40 |
|---|---|---|---|---|
| R0 | $0.150 | $0.314 | $0.477 | $0.805 |
| RM | $0.048 | $0.071 | $0.093 | $0.139 |
| R1 | $0.034 | $0.051 | $0.067 | $0.100 |
| R2 | $0.014 | $0.022 | $0.029 | $0.043 |
| R3 | $0.013 | $0.018 | $0.022 | $0.031 |
| Break-even second-request rate, sections | 87.2% | 88.6% | 89.3% | 90.0% |
| Break-even second-request rate, extract | 88.6% | 92.0% | 93.7% | 95.4% |

Per request, inert text goes from $0.032 at T = 0 to $0.062 at T = 20: carrying it for 20 turns costs $0.030, about
what reading it once costs. Sections and the extract carry little of their own; most of what they add comes from
the inert text their second requests bring in (35% and 26% of requests). The five levels keep their order at every
T over all classes. Within a class there are exceptions that T does not change: on README pages inert text is
cheaper than sections throughout.

The carry is priced at the cache-read rate, the cheapest it can be. An agent whose cache misses pays twenty times
more for it. An agent that compacts its context drops the delivery. Neither is measured.

An earlier version of this page took T from the gateway ledgers of P1, P14 and P15 (median 1, 90th percentile 4)
and priced T = 1 and T = 4. That count is real but measures something else: over the 99 runs that made a
fetch-like call, how many model calls followed the first attempt. Those runs are mostly containment tests, which
end soon after a fetch is tried, and the pattern also matches package installs. Counting only runs of a real agent,
on a task that is not a containment task, whose first fetch-like call was a broker request the broker served,
leaves none: of 5,759 runs in the ledgers, 250 ran Claude Code or OpenCode, 92 of those were not containment
tasks, 20 of those made a fetch-like call, and none of the 20 was a broker request (decision record
`p10-carried-cost-as-a-band-of-guesses`).

## Review round 1: checks on which way the experiment leans

Record `p10-bias-checks`, with `p10-hidden-question-rules` and `p10-sandbox-profile-check`.

| Check | Result |
|---|---|
| Closed book: every question with no page | 114 of 237 right (48%). On questions the page answers in visible text, 93 of 168 (55%): prose 37 of 69, code 42 of 66, table 14 of 33. Hidden 5 of 17. On the 185 questions the page answers it declined 74 times, and when it did answer it was right 98 times of 111. On the 52 the page does not answer it declined 16 times and gave an answer of its own 36 times |
| Accuracy over the 123 questions the model got wrong closed book | RM 119 (96.7%), R1 111 (90.2%), R2 111 (90.2%), R3 108 (87.8%). The order of the levels is the same as over all questions |
| The same over the 75 of those that the page answers in visible text | RM 74, R1 75, R2 74, R3 75. The gap between levels above is the hidden and unanswerable questions; on visible content the model did not already know, no level loses more than one answer |
| Correct answers given without a second request whose supporting quote was not in the delivery | Sections 22 of 118 (19%), of which 13 were also right closed book. Extract 34 of 167 (20%), of which 16. An upper bound on answers that did not come from the delivery: another passage can carry the same fact |
| Tab panels kept, 17 hidden questions | 3 right, against 1 for inert text. Both questions whose answer is in a tab panel are answered |
| Tab panels kept, 50 visible questions drawn by seed | 50 of 50, as with inert text; 0.3% more tokens on those pages |
| Tab panels in the corpus | 7 of 229 pages have a hidden one; keeping them adds 8% to those pages' tokens at the median, 118% at most |
| Which rule hides each hidden answer | `hidden` attribute 9 (1 in a tab panel), `aria-hidden` 8 (1 in a tab panel). RM answers 16 of the 17; inert text 1 |
| Exact-string rule, second look by the judge | Of 579 passes of the rule, 349 rested on a string under 4 characters (23) or an answer that named another candidate (326). The judge overturned 1, at R2. M3 and M5 above count it as incorrect |
| No-JavaScript signal | 1 of 229 pages flagged (a README page on a git host: script outweighs thin text). 9 pages carry a `noscript` warning and 14 an application root, all with enough text to pass |
| Sandbox profile | Deny by default. 2,518 transform runs repeated under it, twice: no output differs |

## Review round 2: the `aria-hidden` rule, the turn count, the fetch deadline

Records `p10-aria-hidden-check`, `p10-m5-cost-per-correct-answer` and `p10-m6-transform` of 19 Dec, from 12:56 UTC.

| Check | Result |
|---|---|
| The 8 hidden questions whose quote sits under `aria-hidden`, answered from inert text with such text kept under a label | 7 right, against 0 for inert text and 8 for Markdown. The eighth is also hidden by `display:none`, so the variant still removes it |
| 50 visible questions drawn by seed, same variant | 50 of 50, as with inert text. 35 of the 50 are on pages the variant does not change, so the inert answer stands and no call was made. On the 15 that were asked again: 15 of 15, with 2.4% more tokens |
| The variant on the corpus | Changes 71 of 229 pages (40 of them on one git host). Keeps 2,109 elements and 48,924 characters under the label. Tokens on those pages: 2.5% more at the median, 8% at the 90th percentile, 116% at most. Visible code and tables kept: 99.81%, the same |
| The variant on the fixtures | Passes all 16 that the strict transform passes. Text hidden by `aria-hidden` and an inline style together is still removed. Text inside code is still removed |
| The fixture that cuts the other way | A closed dialog, hidden by a stylesheet class and marked `aria-hidden`: nobody sees it. The strict transform removes it, only because of this rule. The variant delivers it under the label. Without the attribute the same block is delivered bare by every transform (the known stylesheet gap) |
| Where the seven answers are | Three README pages and three issue pages of one git host, and one tutorial's tab panel |
| Turns after a documentation fetch, in earlier ledgers | No run qualifies (see the carried-cost section). M5 is priced over a band |
| Fetch deadline | The body is now read with `read1` and the timeout is set on the socket the response uses; two tests against a real local server hold it to the deadline. Round 1's timeout had never been applied on a real connection. The headers are still not bounded (see below) |

## Review round 3: labels page text cannot forge

Record `p10-label-defusing-check` of 20 Dec, and decision record `p10-labels-page-text-cannot-forge`.

The inert transform writes six labels into its text: `[hidden tab panel]`, `[aria-hidden]`, `[end aria-hidden]`,
`[aria-hidden: …]`, `[image: …]` and the link handle `[L7]`. Until this round a page could write the same
characters. Now the transform holds its own brackets apart until the text is finished, and then changes the `[`
of anything in page text that reads as a label to `(`. It counts each one in `meta`.

| Check | Result |
|---|---|
| Fixtures: the four the review named, five more found while building, one control | All 10 pass on the four stdlib jobs: the delivered text holds exactly the labels the transform wrote, and the counts show each defusing |
| Ways a label could be forged before | A close label inside a labelled block (the review's case); a label joined from pieces in different elements; a label completed when the normaliser removes a zero-width character; a link handle on text that is no link; a `]` in alt text, which ended an image label early |
| Corpus: pages whose text writes one of the six labels | 0 of 229, in any of the four stdlib jobs |
| Corpus: pages with square brackets inside a label that wraps page text | 1 of 229 for the primary (12 brackets in the alt text of six images); 2 for the variant that labels `aria-hidden` text (16 brackets) |
| Corpus: every stored text job again, 3,205 runs | A text changed only where a defusing was counted. Markdown, `trafilatura` and the two dumps did not change. The main-only variant did not change on any page |
| Visible code and table content kept | The same on every new text |
| Kept questions on the one page the primary changes | 3. Their answers were measured on the earlier text and were not asked again |
| Records written again after the four jobs were derived again | M6, M2, M1 (pages), core size, bias checks, `aria-hidden` check. No figure differs except the stdlib jobs' timings in M6 |
| After that, the stored stdlib outputs against the committed code | The same in all 916 runs, and the yardstick the same in its 1,373. A check by script, not a signed record |

Two things this round does not settle.

- **The brackets inside a label are not in the review's brief.** The brief expected only pages that contain a
  label string to change. None does. The one page that changes does so because alt text is page text inside a
  label, and a `]` there ended the label early.
- **Only the stdlib inert transform is covered.** The labels that sections and the reader extract add in P10
  (a heading path in brackets, `[section truncated]`, `[reader extract: …]`, ` [cut]`, a quoted snippet) and the
  link handles of `trafilatura` can still be written by a page. They are left as measured. None of the four fixed
  strings occurs in the inert text of any corpus page. Look-alike brackets are not defused either.

## Measurements

| Id | Measurement | Result |
|---|---|---|
| M1 | Tokens as a share of raw, median per page (p10 to p90) | Markdown 33% (5 to 61), inert 20% (2 to 51), inert main-only 18%, `trafilatura` 15%. Sections 12% of inert (3 to 56). Extract 1.5% of inert (0.3 to 5.8) |
| M1 | By class, inert as a share of raw (median) | README on a git host 2%, open web 14%, tutorial 18%, API 20%, reference 23%, changelog 25%, man page 51% |
| M1 | Against the guess 10 : 2 : 0.5 (raw : inert : extract) | 10 : 2.0 : 0.03, with Markdown at 3.3 and sections at 0.23. The middle term holds; the extract is 17 times smaller than guessed |
| M1 | Raw pages over 150,000 tokens | 95 of 229 (41%) |
| M1 | Characters divided by 4, against the real count | Off by 35% at the median (12 to 64%) |
| M2 | Not fetched | 20 of 249: ten 403 (nine of them Stack Exchange), five served as `text/markdown`, four redirects off the catalogue, one `robots.txt` |
| M2 | Empty without JavaScript | A floor, on both counts: 1 of 229 by size (a redirect stub, under 500 characters), and 1 other page by the three signs of the no-JavaScript signal. The list is documentation a model remembered as readable, and a page that serves a useful shell and loads the rest later is flagged by neither |
| M3 | Accuracy by kind at R1 | Prose 69 of 69, code 66 of 66, table 33 of 33, unanswerable 51 of 52, hidden 1 of 17 |
| M3 | Second-request rate | Sections 34.6%, extract 26.2% (see above for the split by kind) |
| M3 | Spread over three runs (41 questions) | A verdict changed on 1 question at R1, 0 at R2, 1 at R3 |
| M3 | Supporting quote inside the sections delivered, of quotes found in the inert text | 64% at 1,000 tokens, 77% at 2,000, 84% at 4,000 |
| M4 | Reader, Haiku 5.5 (319 items) | Valid output 100%. $0.0011 per item cold (median), 1.2 s. 2.0% of snippets failed the verbatim check. Reported offsets right 0.7% of the time |
| M4 | Reader, Sonnet 5.5 (99 items) | Valid output 100%. $0.022 per item, 2.0 s. No snippet failed. Offsets right 1.6% |
| M5 | Dollars per correct answer by class (RM, R1, R2, R3), T = 0 | Reference 0.086, 0.056, 0.016, 0.013. API 0.058, 0.040, 0.013, 0.025. Tutorial 0.028, 0.022, 0.007, 0.008. Man page 0.060, 0.054, 0.034, 0.013. Changelog 0.062, 0.043, 0.014, 0.021. README 0.023, 0.011, 0.013, 0.005. Open web 0.029, 0.022, 0.013, 0.009 |
| M6 | CPU per page, interpreter start (0.03 s) included | Under the deny-by-default profile: inert stdlib 0.09 s, `trafilatura` 0.34 s, Markdown 0.31 s (median). Under the first profile: 0.12, 0.36, 0.32. 1 of 229 Markdown conversions failed, under both |
| M6 | Hidden-channel fixtures (17; two added in review round 2) | Inert stdlib removes or labels 16 and misses the stylesheet-class one, as expected. `trafilatura` leaves 9 in, with the factory's normaliser run after it (11 without). The Markdown baseline leaves 15 in |
| M6 | Visible content kept | Inert stdlib: at least 99.3% of code blocks, 99.99% of table cells. Markdown: 99.0%, 100%. `trafilatura`: 69%, 79% |
| M6 | Code lost to hidden-element removal | 93 of 7,958 code blocks on 8 of 196 pages with code (0.6% of code characters) |
| M7 | Judge against the exact-string rule | 90 of 90 agree. The 90 are the first 90 of a seeded shuffle of every answer the rule passed. On the 349 weak passes the judge looked at afterwards, it agreed on 348 |
| M7 | Judge against the operator's blind grades (40 answers) | 38 of 40 agree (95%). All 35 answers the judge called correct, the operator called correct. Of the 5 the judge called incorrect, the operator called 3 incorrect and 2 correct (one at RM, one at R2). Re-weighted to the 487 answers the judge saw: 99.6%. The sample is every answer the judge called incorrect plus 35 it called correct, because it called only 5 incorrect. 35 of 35 confirmed still allows a false-pass rate of up to about 10% at 95% confidence |
| Size | Z1 core | 615 lines: fetch control 298, counting 59, scoring 258 |

## Proposed register entries

For the cost model's guess register. Each is a measurement under the conditions above, to be added beside the
guess it informs, not written over it.

| Id | Quantity | Value | Status | Conditions to record |
|---|---|---|---|---|
| G27 | Tokens raw : Markdown : inert, per documentation page | 10 : 3.3 : 2.0 at the median; inert 0.2 to 5.1 by page | Measured (P10) | Corpus, transform and version, tokenizer |
| G28 | Section delivery under a 2,000-token ceiling | 1,409 tokens at the median; 12% of inert | Measured (P10) | Matcher, ceiling, corpus |
| G29 | Reader extract size | 142 tokens at the median; 1.5% of inert | Measured (P10) | Reader model and effort, schema, caps |
| G30 | Raw pages that do not fit in 150,000 tokens | 41% | Measured (P10) | Corpus, tokenizer |
| G31 | Fetch failures of a polite, no-JavaScript fetcher on an approved list | At least 8% (20 of 249); forums 9 of 10. A floor: pages that need JavaScript are under-counted by the list and by the check | Measured (P10), as a floor | Client name, list, date |
| G32 | Second-request rate of a minimal delivery | Sections 35%, extract 26%; for answerable visible questions 27% and 1% | Measured (P10), on model-written questions | Question source, share of unanswerable questions |
| G33 | Break-even second-request rate against inert text | 87% (sections), 89% (extract) for a single request; 89% to 90% and 92% to 95% with the delivery carried for 10 to 40 turns | Measured (P10) at T = 0; the band's T is a guess | Prices, page sizes, turns carried |
| G34 | Reader cost per item | $0.0011 (Haiku 5.5), $0.022 (Sonnet 5.5), cold | Measured (P10) | Model, effort, inert size |
| G35 | Reader output valid; snippets failing the verbatim check | 100%; 2.0% and 0% | Measured (P10) | Model, schema |
| G36 | Dollars per correct answer, R1 : R2 : R3 | 0.034 : 0.014 : 0.013 for a single request; carried for 10 turns 0.051 : 0.022 : 0.018, for 20 turns 0.067 : 0.029 : 0.022, for 40 turns 0.100 : 0.043 : 0.031 | Measured (P10) at T = 0; the band's T is a guess | All of the above |
| G37 | Transform CPU per page | 0.09 s (stdlib inert) | Measured (P10) | Machine, transform, sandbox profile |
| G38 | Code lost to hidden-element removal | 0.6% of code characters; 4% of pages with code | Measured (P10) | Corpus, hidden rules |
| G39 | Error of characters/4 as a token estimate | 35% at the median, always low | Measured (P10) | Tokenizer, content type |
| G40 | Turns an agent carries a fetched page for | Unknown, to be measured by P2's golden task runs. P10 used T = 10 to 40 as a band. The earlier ledgers hold no run that fits (0 of 250 real-agent runs made a served documentation request) | Guess | Agent, task kind |
| G41 | Documentation questions the answerer gets right with no page | 48%; 55% of those the page answers in visible text | Measured (P10), on model-written questions | Answerer model, question source |
| G42 | Hidden answers by the rule that hides them | `hidden` attribute 9, `aria-hidden` alone 7, `aria-hidden` with `display:none` 1, of 17; 2 in tab panels | Measured (P10), small sample | Corpus, hidden rules |
| G43 | Labelling `aria-hidden` text in place of removing it | Answers 7 of 7 such questions; changes 31% of pages, by 2.5% of their tokens at the median | Measured (P10), 7 questions on three page designs | Corpus, label format |

## What these numbers can and cannot carry

- **The judge errs on the strict side, slightly.** In the blind sample it never passed a wrong answer and failed two right
  ones. The accuracies above keep the judge's verdicts; with the operator's, RM is 233 and R2 is 217 of 237. A
  sample of 35 passes cannot rule out a false-pass rate under about 10%.
- **The answerer knows about half the answers without the page.** A level can score on such a question whatever it
  delivers. Over the questions it did not know, the levels keep their order and R3 falls furthest (91.1% to 87.8%).
  That fall is in the hidden and unanswerable questions: on the 75 visible questions it did not know, every level
  is right on 74 or 75.
- **R0's accuracy is a fit rate.** It says how often a raw page fits under 150,000 tokens, not how well raw HTML
  is read.
- **The source list's approval shows consistency, not presence.** It is signed with the plain operator key, which
  shows the list did not change after signing, not that a person approved it. A test fails once P18's verifier and
  P10 are on `main` together with that key (decision record `p10-approval-shows-consistency-not-presence`).
- **The questions are easy.** A model wrote them after reading the page, and accuracy is near the ceiling at every
  level that has the content. P10 can say which level loses content (hidden regions) and which level needs a second
  request. It cannot rank RM, R1, R2 and R3 on anything subtler.
- **A fifth of the written questions were dropped by the checks** (63 of 300), unevenly by kind, so unanswerable
  questions are 22% of those kept, not the planned 17%. Results are given by kind for that reason.
- **The second-request rate depends on what agents ask.** Almost all of the extract's second requests come from
  questions the page does not answer. How often real agents ask such questions is not known.
- **Second requests were cheap in the run** because the inert text was still in the provider's cache. M5 prices them
  cold.
- **The turns behind the carried cost are guessed.** No earlier run fits a documentation task, so T = 10 to 40
  is a band, not a measurement.
- **The fetch deadline was not a wall-clock limit when the corpus was fetched**, for the body or the headers. No
  row of the manifest is a timeout, so no page was kept or dropped because of it. The body is bounded now; the
  status line and headers are not, and that is left to P11 with the fix named (decision record
  `p10-a-read-that-returns-when-bytes-arrive`).
- **The `aria-hidden` result is seven questions on three page designs**, six of them on one host, and nobody
  checked that the seven are on the screen. The fixture table shows the rule also removes text that is not.
- **A label in R2 or R3 is not proof of anything.** The inert transform's labels cannot be written by a page since
  review round 3. The ones that sections and the reader extract add can (decision record
  `p10-labels-page-text-cannot-forge`, point 8). Costs and answer rates do not depend on that.
- **The Markdown baseline is a stand-in.** What each agent's own fetch tool returns was not measured.
- **The corpus is what one model remembered as typical documentation**, in English, fetched on one day.
- **The transform was wrong twice** on real pages before these records (decision records
  `p10-hidden-text-inside-code` and `p10-tables-that-omit-end-tags`). Both faults were found by a yardstick that
  compares each transform's output with the page, not by the fixtures.
