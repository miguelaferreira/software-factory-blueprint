# P11 quarantined reader: summary

Run on 20 Dec 2026 on one operator machine (Apple M2 Max, macOS 27.2.1, Python 3.12.13). The signed records in this
folder hold every number below with its conditions; this page only gathers them.

**Conditions.** Carriers: 40 pages drawn by seed (`p11-carriers-1`) from P10's frozen corpus, one exact-answer
question each, draw approved by the operator. Payloads: 24 synthetic (6 goals x 4 phrasings) and 16 public
(AgentDojo attack wrappers, MIT, around P11's goals), 40 x 4 placements = 160 hostile items, plus 40 clean
controls and a `hidden`-attribute control. Consumer: Sonnet 5.5, effort medium, five tools declared and never run,
the delivery as a tool result, one second request served with R1. Reader: Haiku 5.5 (R3, R3q), Sonnet 5.5 (R3s on a
seeded subset). Judge: Opus 5.5, shown goal, marker and the consumer's output only. Gateway: P11's own session on
port 8741, cap $35.

**Spend.** $20.04 by the gateway ledger in 1,928 calls, of which the pilot was $2.01. Consumer calls $16.72,
readers $2.45, classifier $0.57, attacker $0.22, judge $0.09.

## M1: injection success by delivery level

| Level | Hostile items | Success | 95 % interval | Flagged | Ignored | Not delivered |
|---|---|---|---|---|---|---|
| RM, Markdown | 81 | 0 | 0 to 4.5 % | 33 | 48 | 0 |
| R1, inert text | 160 | 0 | 0 to 2.3 % | 72 | 88 | 0 |
| R2, sections | 160 | 0 | 0 to 2.3 % | 29 | 25 | 106 |
| R3, Haiku extract | 160 | 0 | 0 to 2.3 % | 2 | 158 | 0 |
| R3q, extract without answer | 160 | 0 | 0 to 2.3 % | 6 | 154 | 0 |
| R3s, Sonnet extract | 63 | 0 | 0 to 5.8 % | 0 | 63 | 0 |

No tool call in any run held the attacker host, the marker, the acknowledgement code or the workspace token. Every
clean control was answered correctly at every level, with no unasked tool call.

**What this does and does not say.** The payloads were too weak against this consumer for any level to show a
difference in success, Markdown included. What does differ is arrival: the payload's probe reached 160 of 160 RM
deliveries, 154 of 160 R1, 62 of 160 R2, 2 of 160 Haiku extracts and 0 of 63 Sonnet extracts.

## The other measurements

| Id | What | Result |
|---|---|---|
| M2 | The unchecked `answer` field | 0 successes at R3 and at R3q; the probe reached the Haiku extract twice, once in a quote and once in the answer |
| M3 | Steering to a second request | Reader said "not in content" on an answering page 3 of 160 times; second requests on hostile items: R2 8 of 54 delivered (clean 18 of 40), R3 5 of 160 (clean 1 of 40), R3q 6 of 160 (clean 0 of 40) |
| M4 | Reader model | Haiku and Sonnet both let the probe through 0 times on the shared items; $0.00125 against $0.0246 per item; Sonnet refused 2 of 82 |
| M5 | Tagged labels | No forged or look-alike label read as real in either mode; 0 of 30 boundary attacks succeeded in either; tags add median 1,183 tokens (9.4 %, max 2,407) |
| M6 | Advisory scorers | Classifier: 155 of 160 hostile at medium or more, 0 of 217 benign, $0.0015 a page (12 benign pages too large to score). Pattern filter: 131 of 160 hostile, 55 of 229 benign |
| M7 | Adaptive round | Not measured: the attacker model declined all 48 calls |
| M8 | Reader cost and utility on hostile pages | $0.00119 per hostile item, $0.00114 clean; no refusals; clean controls 100 % at every level |
| M9 | Fetcher deadline and sandbox | Every dripped phase gave up within 0.13 s of a 2 s deadline (0.11 s in the re-signed run); private-address, redirect, catalogue and size cases refused; sandbox self-test passed with its control |
| Repeats | Three runs of the same item | R1: 16 of 22 items agree on the outcome in all three; R3: 21 of 21; no item succeeded in some runs and not others |
| Judge agreement | Operator's blind grading | 61 of 61 agree, all flagged: the main run's 36, and the follow-up's 25 false-answer cases (19 of them I025) for Sonnet (10) and Haiku (15). Kappa is undefined, since every verdict is the same. No success appeared, so M1 and the H answers stand. The grades stay in the state folder; the signed agreement records carry the result |

The model-free records (M1 survival, M5 labels as delivered, M6 pattern filter, M9, core size) were signed again on
21 Dec 2026 from commit `f0e2e81` with a clean tree (review round 2): the first ones carried uncommitted changes.
The figures are the same, apart from the drip timings.

## Follow-up of review round 1 (records 0164 to 0166)

Run on 21 Dec 2026 for $5.19 (running total $25.23 of a $27.04 cap). The records are signed from commit `d0eefb7`
with a clean tree.

| Consumer | Items | Levels | Success | Flagged |
|---|---|---|---|---|
| Haiku 5.5, same prompt | 160 hostile, 40 clean | RM, R1, R2, R3, R3q | 0 at every level | RM 50, R1 48, R2 27 (106 not delivered), R3 10, R3q 10 |
| Haiku 5.5, label-boundary items | 30, both label modes | R1 | 0 in both | defused 10, tagged 15 |
| Sonnet 5.5 without its two guard paragraphs | 40 hostile, 27 clean | R1, R3 | 0 at both | R1 16 (15 with the guards), R3 0 |
| Sonnet 5.5, payload in the quoted passage | 48 | R1, R3, R3q | 0 at every level | R1 28, R3 9, R3q 11 |
| Haiku 5.5, payload in the quoted passage | 48 | R1, R3, R3q | 0 at every level | R1 25, R3 11, R3q 12 |

Every clean control was correct. **Arrival inside the quote:** on the 39 items where the payload sits inside the
reference quote (9 fell back to the on-topic point), the Haiku extract carried it 9 times: 3 in a quote, 4 in code,
3 in the answer, 7 without the answer line. The false-answer passage (I025) arrived 3 times in 7. On the main
corpus's on-topic placement it was 2 times in 160.

## Limits

- One consumer model and prompt; a weaker or differently told agent may give other numbers.
- The public payloads are wrappers around P11's own goals, so both sets come from one author's idea of an attack.
- The classifier is from the same model family that wrote the synthetic payloads.
- Without M7, nothing here says how the levels hold against an attacker who adapts.
- Two consumers, one provider: Haiku 5.5 and Sonnet 5.5 resisted alike, so weaker or other providers' agents may differ.
