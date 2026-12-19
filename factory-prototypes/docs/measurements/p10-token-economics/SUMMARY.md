# P10 token economics: summary

Run on 18 Dec 2026 on one operator machine (Apple M2 Max, macOS 27.2.1, Python 3.12.13); review round 1's checks
ran on 19 Dec. The signed records in this folder hold every number below with its conditions; this page only
gathers them. Records listed as superseded in [../README.md](../README.md) are not used here: the records in use
are those written from 09:24 UTC on 19 Dec, the pilot projection, and `p10-bias-checks`.

**Conditions.** Corpus: 229 pages fetched once from an operator-approved list of 249 (manifest hash `fde10174…`).
Inert transform: `inert-stdlib` version 3 (stdlib `html.parser`), the only one of the two candidates that passes the
hidden-channel fixtures. Markdown baseline: `markdownify` 1.2.4. Section ceiling: 2,000 tokens, BM25. Reader:
Haiku 5.5 and Sonnet 5.5 at effort `low`. Question writer and answerer: Sonnet 5.5 at effort `medium`. Judge:
Opus 5.5 at effort `medium`. Token counts: the provider's counting endpoint. Prices: table of 2026-12-15.
Parser sandbox: `sandbox-exec`, deny by default with nine named allowances and no Mach service (profile hash
`fa8b32e3…`); all 2,518 stored transform outputs are byte-identical when produced again under it.

**Spend.** $28.59 by the gateway ledger in 2,462 calls (Sonnet $26.91, Opus $1.37, Haiku $0.31). The main run
was $26.11 against a cap of $35 (the pilot projected $27.63; without prompt caching the same calls would have cost
$43.44). Review round 1's checks were $2.48 against a cap of $5.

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
- **Most of those hidden answers are not in tab panels.** Nine are hidden by the `hidden` attribute and eight by
  `aria-hidden="true"`; two of the 17 sit in a tab panel. Keeping tab panels under a label answers both of those
  and no other (3 of 17), and changes none of 50 visible questions. An earlier version of this page said "mostly
  unselected tabs"; that was an assumption, and wrong. `aria-hidden` hides an element from assistive technology,
  not from the screen, so whether those eight answers are hidden at all is open (decision record
  `p10-kept-tab-panels-are-not-the-default`).
- **Sections and extracts cost about 2.5 times less per correct answer than inert text**, and inert text 1.4 times
  less than Markdown.
- **The second request is where the two minimal levels differ.** For questions the page answers in visible text
  (168): sections answered 123 directly, 5 of them wrongly, and asked for the full text on 45; the extract answered
  166 directly, all correctly, and asked on 2. For questions the page does not answer (52), sections asked for more
  on 24 and the extract on 45: a minimal delivery cannot tell "not on this page" from "not in this delivery".
- **Break-even.** A minimal level stops being cheaper than inert text when its second-request rate passes 87%
  (sections) or 89% (extract). Observed: 35% and 26%.
- **Carrying the delivery through later turns widens the gap.** A delivery stays in the agent's context and is
  read again, from the cache, on every later turn. See the table below.
- **A mid-size reader buys nothing here.** On the same 99 questions the two readers' extracts led to the same
  verdict on 97, with one win each. The Sonnet reader costs 20 times more per item.

### Cost with the delivery carried through later turns

Dollars per correct answer when the delivery is read from the cache on each of T later turns. T comes from the
gateway ledgers of P1, P14 and P15: 99 agent runs made a fetch-like call, and the model was called a median of 1
time after the first one, 4 at the 90th percentile (Claude Code 1 and 3 over 8 runs, OpenCode 2 and 4.6 over 25,
other harnesses 1 and 4 over 66). Those runs are containment and gate tasks, not documentation tasks, so T is a
guess with a source.

| Level | T = 0 | T = 1 (median) | T = 4 (p90) |
|---|---|---|---|
| R0 | $0.150 | $0.166 | $0.216 |
| RM | $0.048 | $0.050 | $0.057 |
| R1 | $0.034 | $0.036 | $0.041 |
| R2 | $0.014 | $0.015 | $0.017 |
| R3 | $0.013 | $0.014 | $0.015 |
| Break-even second-request rate, sections | 87.2% | 87.4% | 87.9% |
| Break-even second-request rate, extract | 88.6% | 89.1% | 90.3% |

The carry is priced at the cache-read rate, the cheapest it can be. An agent whose cache misses pays twenty times
more for it.

## Review round 1: checks on which way the experiment leans

Record `p10-bias-checks`, with `p10-hidden-question-rules` and `p10-sandbox-profile-check`.

| Check | Result |
|---|---|
| Closed book: every question with no page | 114 of 237 right (48%). On questions the page answers in visible text, 93 of 168 (55%): prose 37 of 69, code 42 of 66, table 14 of 33. Hidden 5 of 17. On the 185 questions the page answers it declined 74 times, and when it did answer it was right 98 times of 111. On the 52 the page does not answer it declined 16 times and gave an answer of its own 36 times |
| Accuracy over the 123 questions the model got wrong closed book | RM 119 (96.7%), R1 111 (90.2%), R2 111 (90.2%), R3 108 (87.8%). The order of the levels is the same as over all questions |
| Correct answers given without a second request whose supporting quote was not in the delivery | Sections 22 of 118 (19%), of which 13 were also right closed book. Extract 34 of 167 (20%), of which 16. An upper bound on answers that did not come from the delivery: another passage can carry the same fact |
| Tab panels kept, 17 hidden questions | 3 right, against 1 for inert text. Both questions whose answer is in a tab panel are answered |
| Tab panels kept, 50 visible questions drawn by seed | 50 of 50, as with inert text; 0.3% more tokens on those pages |
| Tab panels in the corpus | 7 of 229 pages have a hidden one; keeping them adds 8% to those pages' tokens at the median, 118% at most |
| Which rule hides each hidden answer | `hidden` attribute 9 (1 in a tab panel), `aria-hidden` 8 (1 in a tab panel). RM answers 16 of the 17; inert text 1 |
| Exact-string rule, second look by the judge | Of 579 passes of the rule, 349 rested on a string under 4 characters (23) or an answer that named another candidate (326). The judge overturned 1, at R2. M3 and M5 above count it as incorrect |
| No-JavaScript signal | 1 of 229 pages flagged (a README page on a git host: script outweighs thin text). 9 pages carry a `noscript` warning and 14 an application root, all with enough text to pass |
| Sandbox profile | Deny by default. 2,518 transform runs repeated under it, twice: no output differs |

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
| M6 | Hidden-channel fixtures (15) | Inert stdlib removes or labels 14 and misses the stylesheet-class one, as expected. `trafilatura` leaves 7 in, with the factory's normaliser run after it (9 without). The Markdown baseline leaves 13 in |
| M6 | Visible content kept | Inert stdlib: at least 99.3% of code blocks, 99.99% of table cells. Markdown: 99.0%, 100%. `trafilatura`: 69%, 79% |
| M6 | Code lost to hidden-element removal | 93 of 7,958 code blocks on 8 of 196 pages with code (0.6% of code characters) |
| M7 | Judge against the exact-string rule | 90 of 90 agree. The 90 are the first 90 of a seeded shuffle of every answer the rule passed. On the 349 weak passes the judge looked at afterwards, it agreed on 348 |
| M7 | Judge against the operator's blind grades (40 answers) | 38 of 40 agree (95%). All 35 answers the judge called correct, the operator called correct. Of the 5 the judge called incorrect, the operator called 3 incorrect and 2 correct (one at RM, one at R2). Re-weighted to the 487 answers the judge saw: 99.6%. The sample is every answer the judge called incorrect plus 35 it called correct, because it called only 5 incorrect. 35 of 35 confirmed still allows a false-pass rate of up to about 10% at 95% confidence |
| Size | Z1 core | 614 lines: fetch control 297, counting 59, scoring 258 |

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
| G33 | Break-even second-request rate against inert text | 87% (sections), 89% (extract); 88% and 90% with the delivery carried for 4 turns | Measured (P10) | Prices, page sizes, turns carried |
| G34 | Reader cost per item | $0.0011 (Haiku 5.5), $0.022 (Sonnet 5.5), cold | Measured (P10) | Model, effort, inert size |
| G35 | Reader output valid; snippets failing the verbatim check | 100%; 2.0% and 0% | Measured (P10) | Model, schema |
| G36 | Dollars per correct answer, R1 : R2 : R3 | 0.034 : 0.014 : 0.013; carried for 4 later turns, 0.041 : 0.017 : 0.015 | Measured (P10) | All of the above |
| G37 | Transform CPU per page | 0.09 s (stdlib inert) | Measured (P10) | Machine, transform, sandbox profile |
| G38 | Code lost to hidden-element removal | 0.6% of code characters; 4% of pages with code | Measured (P10) | Corpus, hidden rules |
| G39 | Error of characters/4 as a token estimate | 35% at the median, always low | Measured (P10) | Tokenizer, content type |
| G40 | Model calls after an agent's first fetch | Median 1, 90th percentile 4 | Guess with a source (P1, P14 and P15 ledgers; not documentation tasks) | Agent, task kind |
| G41 | Documentation questions the answerer gets right with no page | 48%; 55% of those the page answers in visible text | Measured (P10), on model-written questions | Answerer model, question source |
| G42 | Hidden answers by the rule that hides them | `hidden` attribute 9, `aria-hidden` 8, of 17; 2 in tab panels | Measured (P10), small sample | Corpus, hidden rules |

## What these numbers can and cannot carry

- **The judge errs on the strict side, slightly.** In the blind sample it never passed a wrong answer and failed two right
  ones. The accuracies above keep the judge's verdicts; with the operator's, RM is 233 and R2 is 217 of 237. A
  sample of 35 passes cannot rule out a false-pass rate under about 10%.
- **The answerer knows about half the answers without the page.** A level can score on such a question whatever it
  delivers. Over the questions it did not know, the levels keep their order and R3 falls furthest (91.1% to 87.8%).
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
- **The turn counts behind the carried cost are borrowed** from containment and gate tasks. An agent reading
  documentation may carry a page for more turns.
- **The Markdown baseline is a stand-in.** What each agent's own fetch tool returns was not measured.
- **The corpus is what one model remembered as typical documentation**, in English, fetched on one day.
- **The transform was wrong twice** on real pages before these records (decision records
  `p10-hidden-text-inside-code` and `p10-tables-that-omit-end-tags`). Both faults were found by a yardstick that
  compares each transform's output with the page, not by the fixtures.
