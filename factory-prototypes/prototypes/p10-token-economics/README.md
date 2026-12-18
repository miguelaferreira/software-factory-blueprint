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

## Known gaps

- **The source-list approval shows consistency, not presence.** It is signed with the plain operator key in
  `.factory/keys`, which any process running as the operator can use. It shows the list did not change after it was
  signed, not that a person approved it. Once P18 is merged, the approval becomes a P18 confirmation request with a
  presence signature. A unit test (`test_the_approval_moves_to_a_presence_signature_once_p18_is_here`) fails as soon
  as P18's verifier is in the checkout and the approval still uses the plain key. Record
  `p10-approval-shows-consistency-not-presence`.
- **The fetcher is a host process**, not a Z3 sandbox (record `p10-host-fetcher-with-address-checks`, point 8).
- **Text hidden by a stylesheet class is not removed** by any transform here; that needs a style engine.

## What P10 does not do

Real coding tasks run each way (they need agents in cells, so containers), JavaScript rendering, the
rendered-versus-source hidden-text diff, injection resistance (P11), packages (P12) and shared verdicts (P13).
The question-and-answer proxy says whether a model can answer a question about a page from a delivery. It does not
say whether a task succeeds.
