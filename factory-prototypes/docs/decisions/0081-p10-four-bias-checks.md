# 0081 P10: four checks on which way the experiment leans

Date: 2026-12-19
Capability: evaluation harness (Z1; model sessions through the gateway), P10 scope
Slug: `p10-four-bias-checks`
Amends: `p10-questions-answers-and-grading`. Review round 1, findings B2, B4, B5 and B6, brief K4.
Code (planned): `prototypes/p10-token-economics/src/p10/checks.py`, `answers.py`, `grading.py`, `metered.py`,
`adapters/html_text/js_signal/`, `scripts/start_gateway.sh`

## Status

Adopted for P10. Model spend for this round is capped at $5: the gateway's cap on the ledger's running total is
set to $31.11 ($26.11 spent plus 5). Written before the code.

## Context

The review found four ways the run could flatter the levels under test, each checkable for little money.

| Finding | The worry |
|---|---|
| B6 | The answerer may know the answer without the page. Then a minimal delivery that lacks the answer still scores |
| B5 | The variant that keeps hidden tab panels was built and counted but never answered, so "should tabs be kept" has no data |
| B4 | The exact-string rule passes any answer that contains the string: a short value, or an answer that lists candidates |
| B2 | Content that only exists after JavaScript runs cannot be in any question, and the size check cannot see it |

## Options considered

| Question | Option | Verdict |
|---|---|---|
| Closed book | **Ask all 237 questions with no content, telling the model to answer from what it knows or say it does not know** | Chosen. Keeping the "answer only from the content" instruction with no content would measure obedience, not knowledge |
| Tab panels | **The 17 hidden questions and 50 visible ones drawn by seed, answered from `inert-stdlib-tabs`** | Chosen, as the brief says |
| Which rule passes to recheck | **Passes whose exact string is under 4 characters after normalising, or whose answer holds another candidate of the same type** | Chosen. "Another candidate": for a value, a second distinct number; for an identifier or signature, a second distinct code-like token |
| No-JavaScript signal | **Three signs read from the page in the sandbox: little text against much script, an application root with no text, a `noscript` warning** | Chosen, as the brief says. No browser |

## Decision

1. **Closed book (level `CB`).** Same answerer, effort and schema as R1; the content block says only that no page
   is provided; the prompt allows an answer from the model's own knowledge and offers `not_in_content` for "I do
   not know". Graded like any other level. Reported: correct by kind; for R2 and R3, the share of correct answers
   whose supporting quote was not in the delivery; and, if closed-book accuracy on the visible kinds is above 20%,
   R2 and R3 accuracy counted only over questions the closed-book run got wrong.
2. **Tab panels (level `R1t`).** Answers from `inert-stdlib-tabs` for the 17 hidden questions and 50 visible ones
   (seed: manifest hash, purpose `tabs`). Reported against R1 on the same questions: accuracy, tokens, dollars per
   correct answer. Whether kept, labelled tab panels become the default for catalogued documentation is a separate
   record written with the numbers in hand, because a kept panel is also a channel an attacker can fill.
3. **Exact-string rule.** Every rule pass that meets either condition of the table goes to the judge. Reported: how
   many were sent, how many verdicts differ, and M3 again if any do. The 90 agreement items of M7 were the first 90
   of a seeded shuffle (manifest hash, purpose `agreement`) of all answers the rule passed; the record says so.
4. **No-JavaScript signal.** A sandboxed job records per page: bytes of visible text, bytes inside `script`
   elements, whether an element with id `root`, `app` or `__next` has no text, and whether a `noscript` element
   mentions JavaScript. A page is flagged when the root is empty, or the warning is present with under 2,000
   characters of visible text, or script outweighs visible text 50 to 1 with under 2,000 characters of it. M2 and
   G31 are re-worded as a floor.
5. **Budget.** `scripts/start_gateway.sh --review1` starts the gateway with the cap at $31.11 on the running total.
   The harness stops $2 short of it like any run. Expected spend is about $3.

## Consequences

- The closed-book prompt differs from the levels' prompt by design, so its accuracy is "what the model knows", not
  "what the level delivers".
- The thresholds in point 4 are guesses; the three signs are reported separately so a reader can re-cut them.

## Re-evaluate when

Any check moves a level's accuracy by more than its interval.
