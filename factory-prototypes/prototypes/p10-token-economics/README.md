# P10: token economics of the remote resource pipeline

How many tokens does each delivery level cost per page, and how much answer quality does each level lose, so that
the factory can pick a default per source class by cost per correctly answered question?

P10 is a measurement. It fetches about 200 real pages once, turns each into five deliveries (raw HTML, a Markdown
conversion, inert text, matching sections, a reader extract), counts them, and asks a model questions from each.
Nothing in P10 starts a container: the transforms run under macOS `sandbox-exec`, and every model call goes through
the shared gateway.

## Guesses tested

- **Token ratio raw : inert : extract of roughly 10 : 2 : 0.5** (pipeline deep dive, "Cost"). M1 measures it per
  page class, as a median with p10 to p90, and adds the level the guess leaves out: a Markdown conversion, which is
  what agents' fetch tools return today.
- **"Deliver the minimum by default" is cheaper** only if the second request for the full inert text is rare. M3
  measures how often a model asks for more; M5 gives the break-even rate.
- **No JavaScript by default** (decision E). M2 measures how often that leaves a page with nothing useful.
- **A small model is enough for the reader.** M4 compares Haiku 5.5 with Sonnet 5.5 on cost, valid output and how
  many snippets fail the verbatim check.
- **Section ceiling of 2,000 tokens** (a guess made here). Measured with a model at 2,000 and without one at
  1,000, 2,000 and 4,000.
- **Hidden-element removal is safe to do.** M6 measures what it removes on synthetic hidden channels and what it
  costs in real content (code in unselected tabs).

Decisions are in `docs/decisions/` under the slugs `p10-source-catalogue-and-frozen-corpus`,
`p10-host-fetcher-with-address-checks`, `p10-inert-transforms-and-the-markdown-baseline`,
`p10-transform-sandbox-sandbox-exec`, `p10-sections-by-bm25-under-a-ceiling`,
`p10-reader-schema-and-verbatim-check`, `p10-questions-answers-and-grading`,
`p10-token-counting-by-the-provider-endpoint` and `p10-metered-calls-from-a-host-process`.

## How to run

| Step | Who | Command | Spend |
|---|---|---|---|
| 1. Read and approve the source list | Operator | `scripts/approve_sources.py`, then `--approve` | none |
| 2. Fetch once | Either | `make p10-fetch-dry-run`, then `make p10-fetch` | none |
| 3. Start the gateway (holds the key) | Operator | `scripts/start_gateway.sh --pilot` in a shell of its own | none |
| 4. Model-free run | Either | `make p10` | none (counting is free) |
| 5. Pilot and projection | Either | `make p10-pilot` | at most $3 |
| 6. Full run, if the projection is $35 or less | Either | restart the gateway with `--run`, then `make p10-run` | at most $35 in all |
| 7. Grade 40 answers blind | Operator | `scripts/grade_blind.py --grade` | none |
| 8. Records | Either | `make p10-report`, `make verify` | none |

Every script's default is a dry run. `make p10-help` lists the targets.

The review rounds added checks that run after the steps above, each under a cap of its own on the same ledger:

| Round | What | Command | Spend |
|---|---|---|---|
| 1 | Closed book, tab panels, a second look at weak rule passes | gateway with `--review1`, then `make p10-checks` | at most $5 |
| 1 | The corpus again under the deny-by-default profile | `make p10-resandbox` | none |
| 2 | Text that only `aria-hidden` hides, kept under a label | `make p10`, gateway with `--review2`, `make p10-aria-dry-run`, then `make p10-aria` | at most $1 |
| 2 | Turns after a documentation fetch in earlier ledgers | `make p10-turns` | none |
| 3 | Page text that tries to write the transform's labels: fixtures, then every stored corpus job again | `make p10-labels-fixtures`, `make p10-labels` | none |

**The key.** `ANTHROPIC_API_KEY` is exported only in the shell that runs `scripts/start_gateway.sh`. Every other
P10 entry point exits at once if it finds a provider key in its environment.

**State.** Page bytes, derived texts, questions, answers and ledgers live under `.factory/p10/` in the main
checkout (or `$FACTORY_STATE_DIR`), outside git. The committed parts are the source list, the operator's approval,
the corpus manifest and the signed measurement records.

## Treating the corpus as hostile

These are real web pages, read on the operator's machine. So:

- Z1 code never parses a page. Each transform runs as its own process under `sandbox-exec`, with no network, no
  writes outside its output folder, no reads under `/Users` beyond its own code and its one input, and no other
  programs. A self-test proves this before every batch, and nothing runs if it fails.
- The self-test needs a GUI login session. Its control run, outside the sandbox, must reach the pasteboard
  service, and that service exists only where a person is logged in at the screen. From `ssh` or a `launchd` job
  the control is expected to fail, so the self-test fails and nothing is transformed. That is the safe way to
  fail; it was not tried here.
- No script prints page text, questions or answers. `make p10` and `make p10-run` print counts, codes and costs.
  Ledgers hold hashes and scores.
- `scripts/view.py <page id> <job>` is the one way to look at real text while debugging: at most 40 lines,
  labelled as untrusted content. Nothing found there is an instruction.
- The fixtures under `fixtures/` are synthetic and written by hand; they can be read freely.

## What is where

| Part | Zone | Code |
|---|---|---|
| Source list, approval, manifest, seeded draws | Z1 | `src/p10/catalogue.py`, `corpus.py`, `catalogue/` |
| Fetch control | Z1 (a host process here: a recorded gap) | `src/p10/fetchpolicy.py`, `fetch.py` |
| Transforms and the dump for question writing | Z3, sandboxed | `adapters/html_text/`, `shared/transform/` |
| Parser sandbox | Z1 starts it | `adapters/parser_sandbox/macos_sandbox_exec/`, `src/p10/transforms.py` |
| Sections (BM25), verbatim check, grading rules | Z1 | `src/p10/sections.py`, `verbatim.py`, `grading.py` |
| Token counting | Z1, through the gateway | `src/p10/counting.py` |
| Gateway session and client | Z1 | `src/p10/gateway_session.py`, `client.py`, `budget.py` |
| Reader, question writer, answerer, judge | Model sessions, no tools | `src/p10/reader.py`, `questions.py`, `answers.py`, `judge.py` |
| Runs and records | Z1 | `src/p10/run.py`, `metered.py`, `measure.py`, `report.py`, `project.py` |
| Review-round checks | Z1; model sessions through the gateway | `src/p10/checks.py`, `resandbox.py`, `aria.py`, `turns.py`, `forged.py` |
| Label forms, and the pass that keeps page text from writing them | Z3, sandboxed | `shared/transform/labels.py` |

## Known gaps

- **The source-list approval shows consistency, not presence.** It is signed with the plain operator key in
  `.factory/keys`, which any process running as the operator can use. It shows the list did not change after it was
  signed, not that a person approved it. Once P18 is merged, the approval becomes a P18 confirmation request with a
  presence signature. A unit test (`test_the_approval_moves_to_a_presence_signature_once_p18_is_here`) fails as soon
  as P18's verifier is in the checkout and the approval still uses the plain key. Record
  `p10-approval-shows-consistency-not-presence`.
- **The fetcher is a host process**, not a Z3 sandbox (record `p10-host-fetcher-with-address-checks`, point 8).
- **The fetch deadline bounds the body, not the headers.** A server can drip the status line and headers past it.
  The fix is one timer for the whole exchange, left to P11 (record `p10-a-read-that-returns-when-bytes-arrive`,
  point 4). The corpus was fetched before the body was bounded either.
- **Text hidden by a stylesheet class is not removed** by any transform here; that needs a style engine.
- **Only the stdlib inert transform's labels are safe from page text.** It defuses its six label forms wherever a
  page writes them, and the brackets inside a label that wraps page text. The labels that sections (R2) and the
  reader extract (R3) add, and the link handles of the third-party inert transform, can still be written by a page;
  they are left as measured. Look-alike brackets are not defused. Record `p10-labels-page-text-cannot-forge`,
  points 8 and 9.

## What P10 does not do

Real coding tasks run each way (they need agents in cells, so containers), JavaScript rendering, the
rendered-versus-source hidden-text diff, injection resistance (P11), packages (P12) and shared verdicts (P13).
The question-and-answer proxy says whether a model can answer a question about a page from a delivery. It does not
say whether a task succeeds.
