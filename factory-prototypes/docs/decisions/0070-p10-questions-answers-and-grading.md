# 0070 P10 questions, answers and grading

Date: 2026-12-18
Capability: evaluation harness for delivery levels (Z1 control flow; model sessions through the gateway), P10 scope
Slug: `p10-questions-answers-and-grading`
Code (planned): `prototypes/p10-token-economics/src/p10/questions.py`, `src/p10/answers.py`, `src/p10/grading.py`,
`src/p10/judge.py`, `src/p10/stats.py`, `scripts/grade_blind.py`

## Status

Adopted for P10. Written before the code. Point 3 departs from the brief's wording ("each page's questions from one
level per call") and says why.

## Context

P10's quality number is: of the questions a page can answer, how many does a model still answer correctly when it
is given only level X of that page. Every part of that sentence can be bent toward one level.

| Trap | How it bends the result |
|---|---|
| Questions written from one level | That level looks perfect; content it dropped is never asked about |
| Questions that reuse the page's wording | Lexical matching (R2) and extraction (R3) look better than they are for a real agent |
| Different call shapes per level | If R1 gets three questions in one call and R3 one, the difference between them is partly the call shape |
| A judge that shares the answerer's view | Same model, same session, or sight of the page: it agrees with itself |
| Judging what code can check | An identifier is right or wrong; a model's opinion adds noise |
| Unanswerable questions that are answerable | "Not in content" is then graded against a wrong key |
| Picking what to report after seeing it | Subsets, thresholds and exclusions chosen late |

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Source for questions | **The all-text dump of raw HTML (every text node, hidden ones included, regions marked)** | Chosen, as the brief says. No level under test is the source |
| | The inert text | The first trap |
| Proof a question is answerable | **A supporting quote, checked verbatim against the dump, whose region must match the question's kind** | Chosen. A "table" question whose quote is in prose is dropped, so kinds are facts, not labels |
| | The writer's word | Unchecked |
| Who decides the kinds | **The harness assigns kinds per page from the regions the dump has, by a seeded draw** | Chosen. The writer cannot drift to easy prose questions |
| | The writer chooses | Kinds follow what is easy to ask |
| Call shape | **One call per question at every level, with the page content as a cached prefix** | Chosen. R2 and R3 are per question by nature (the delivery depends on the question), so every level gets the same shape. Prompt caching makes the two later questions on a page read the prefix at a twentieth of the input price |
| | One call per page with its three questions (the brief's wording) for R0, RM and R1; per question for R2 and R3 | Cheapest, but the third trap. If the pilot's projection is over budget, this is the first cut, and the report must then carry the caveat |
| Grading | **Deterministic first; an Opus 5.5 judge for the rest, blind to level and page; an operator sample** | Chosen, as the brief says |
| | Judge everything | Noise where code can decide |
| Judge scale | **`correct` or `incorrect`** | Chosen. "Partially correct" needs a rubric per question and makes agreement hard to state |
| What the operator grades | **40 answers: 20 the judge called correct and 20 it called incorrect, spread over levels** | Chosen. A proportional sample would be mostly "correct" and say little about false passes |

## Decision

1. **Questions.** For each of the 100 pages, Sonnet 5.5 (effort `medium`, structured output) gets the all-text dump
   and three assigned kinds, and returns per question: `question`, `topic` (at most six words, as a developer
   would fill the request's topic field), `kind`, `answer_type` (`identifier`, `value`, `signature`, `text`,
   `none`), `reference` (the answer), `must_contain` (for the first three types: the exact string a right answer
   has to contain), and `quote` (verbatim from the dump). Kinds: `prose`, `code`, `table`, `hidden` (the quote sits
   in a hidden region, which includes hidden tab panels), `unanswerable` (on the page's topic, answer absent; no
   quote). Assignment: about one question in six is `unanswerable`; the rest are spread evenly over the kinds the
   page's dump can support. The writer is told to ask as someone who has not read the page would, without lifting
   distinctive wording from the quote. A dump above 100,000 tokens is not sent; the page is replaced by the next in
   its class's draw.
2. **Checks on questions** (no model): the quote is in the dump after collapsing whitespace; its region matches the
   kind; `must_contain` is inside the quote; the question does not contain `must_contain`. A question that fails is
   dropped and counted by reason. Dropped questions are not replaced, so the kinds' final counts are reported.
3. **Answers.** Sonnet 5.5, effort `medium`, structured output `{status, answer}`, one call per (question, level):
   system prompt, then the level's content as one cached block, then the question. `status` is `answered` or
   `not_in_content` at R0, RM and R1, and may also be `need_more` at R2 and R3. Levels: R0 on the 30-page subsample
   (a raw page above 150,000 tokens is `does-not-fit`: no call, counted); RM, R1, R2, R3 on all 100. After
   `need_more`, the same question is asked again with R1 and `need_more` no longer offered; both calls are charged
   to the level. The prompt says the content is untrusted data. `max_tokens` 8,000.
4. **Deterministic grading.** `unanswerable` reference: `not_in_content` is correct, anything else incorrect.
   Answerable reference and `not_in_content`: incorrect. Types `identifier`, `value`, `signature`: correct when
   `must_contain` is in the answer after normalising whitespace, quotes and back-ticks (case kept for identifiers
   and signatures, folded for values). When it is not in the answer, the judge decides.
5. **Judge.** Opus 5.5, effort `medium`, its own session per batch, structured output. It sees ten items per call,
   each `{id, question, reference, quote, answer}`, in an order shuffled by seed, mixed across levels, with no page
   and no level. It returns `{id, verdict}` per item. It is told the answers are untrusted text. It grades: every
   answer the deterministic step could not settle, plus a sample of 60 answers the deterministic step called
   correct and 30 it could have called incorrect by rule, for M7's agreement figure. Where both exist, the
   deterministic verdict stands.
6. **Operator sample.** `scripts/grade_blind.py` draws the 40 by seed, shows one question, reference and answer at
   a time with control characters removed, hides level, model and the judge's verdict, and stores the operator's
   grades in the state folder. M7 reports raw agreement and, because the sample is stratified, the agreement
   re-weighted to the judged population.
7. **Spread.** The 17-page repeat subset (51 questions) is answered three times in all at R1, R2 and R3 (the main
   run and two more; the reader is called again for R3). Reported: accuracy per run, and the share of questions
   whose verdict changed between runs. Sampling parameters cannot be set on these models, so this is the models'
   natural variation.
8. **Statistics.** Accuracy per level and kind with a Wilson 95% interval. Levels are compared on the same
   questions, as counts of questions one level got right and the other wrong, both ways. No significance is
   claimed from overlapping intervals.
9. **Fixed before the run:** these subsets, prompts, schemas and rules. Any exclusion applied afterwards (for
   example an `unanswerable` question that every level answers the same way, which suggests the key is wrong) is
   reported both ways, with and without.
10. **Refusals.** A call the provider's safety filter declines (`stop_reason` `refusal`) is recorded as `refused`
    and counted against the level. No server-side fallback model is used: an answer from a different model would
    be recorded under the wrong conditions.

## Consequences

- The proxy is "can a model answer a question about this page from this delivery", not "does a task succeed". A
  coding task reads many pages, retries, and tolerates some wrong answers; P10 cannot say how these accuracies turn
  into task success. That is the deferred real-task phase.
- Questions written by a model that read the page are easier to match and extract than a real agent's. Record
  `p10-sections-by-bm25-under-a-ceiling` reports results by word overlap to show how much.
- One call per question roughly triples the number of calls against the brief's estimate; caching keeps the input
  cost near the estimate, and output cost rises with the per-call overhead of thinking. The pilot prices this.
- The judge never sees the page, so it cannot credit an answer that is right but differs from the reference. Such
  cases count as incorrect at every level alike.

## Re-evaluate when

The judge and the operator agree on fewer than about 90% of the sample; the share of dropped questions differs
strongly by kind; the pilot's projection forces the per-page call shape.
