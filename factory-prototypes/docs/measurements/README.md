# Measurements

One folder per prototype. Each test session that runs through a make target
adds two kinds of file and overwrites nothing:

- `<UTC time>-<suite>.json`: the measurement record (conditions, metrics,
  per-run evidence summary, test outcomes, ledger head).
- `<session>.manifest.json` and `.sig`: the same content, signed by the
  operator's key. Check all signatures with `make verify`.

A measurement replaces a guess in the register only where its conditions
match: machine class, sandbox runtime and version, image digest, agent and
version, model, harness hash, price table version. A factory built with
other choices reruns the prototype and adds its own record.

Summaries per prototype:

- [P1 containment](p1-containment/SUMMARY.md)
- P14 and P15 keep their records under [p14-gate-core/](p14-gate-core/) and [p15-test-integrity/](p15-test-integrity/)
- [P10 token economics](p10-token-economics/SUMMARY.md)
- P10 keeps its records under [p10-token-economics/](p10-token-economics/): one signed record per measurement (M1 to M7, core size), tagged with the corpus manifest hash, the transforms and the models

## Superseded records

Records are never edited. Where a later record replaces one, it is noted here.

| Record | Superseded by | Why |
|---|---|---|
| [p15-test-integrity/20261218T110733Z-p15-m5-m7.json](p15-test-integrity/20261218T110733Z-p15-m5-m7.json) (M5 part) | [p15-test-integrity/20261218T113105Z-p15-m5-0059.json](p15-test-integrity/20261218T113105Z-p15-m5-0059.json) | Written at a dirty tree, under 0049's sibling rule; M5 was re-judged under 0059 at a clean commit. Its step-9 (M7) rows stand |
| [p15-test-integrity/20261218T110439Z-real-agents-apple-container.json](p15-test-integrity/20261218T110439Z-real-agents-apple-container.json) (step 10 rows) | the same | Its step-10 driver read the scripted agent's `candidates/` folder, so it judged nothing (every row `produced: false`) |
| [p10-token-economics/20261218T202146Z-p10-m6-transform.json](p10-token-economics/20261218T202146Z-p10-m6-transform.json) | [p10-token-economics/20261218T205229Z-p10-m6-transform.json](p10-token-economics/20261218T205229Z-p10-m6-transform.json) | The stdlib inert transform left text hidden inside code blocks in place, and the yardstick for kept content judged table cells by their whole text (record `p10-hidden-text-inside-code`) |
| [p10-token-economics/20261218T202216Z-p10-m2-empty-without-javascript.json](p10-token-economics/20261218T202216Z-p10-m2-empty-without-javascript.json) | [p10-token-economics/20261218T205302Z-p10-m2-empty-without-javascript.json](p10-token-economics/20261218T205302Z-p10-m2-empty-without-javascript.json) | The stdlib inert transform left text hidden inside code blocks in place, and the yardstick for kept content judged table cells by their whole text (record `p10-hidden-text-inside-code`) |
| [p10-token-economics/20261218T202253Z-p10-m1-token-ratios-pages.json](p10-token-economics/20261218T202253Z-p10-m1-token-ratios-pages.json) | [p10-token-economics/20261218T205344Z-p10-m1-token-ratios-pages.json](p10-token-economics/20261218T205344Z-p10-m1-token-ratios-pages.json) | The stdlib inert transform left text hidden inside code blocks in place, and the yardstick for kept content judged table cells by their whole text (record `p10-hidden-text-inside-code`) |
| [p10-token-economics/20261218T203511Z-p10-m6-transform.json](p10-token-economics/20261218T203511Z-p10-m6-transform.json) | [p10-token-economics/20261218T205229Z-p10-m6-transform.json](p10-token-economics/20261218T205229Z-p10-m6-transform.json) | The stdlib inert transform dropped the rows of tables that omit end tags, and the yardstick counted an escaped pipe as a lost cell (record `p10-tables-that-omit-end-tags`) |
| [p10-token-economics/20261218T203537Z-p10-m2-empty-without-javascript.json](p10-token-economics/20261218T203537Z-p10-m2-empty-without-javascript.json) | [p10-token-economics/20261218T205302Z-p10-m2-empty-without-javascript.json](p10-token-economics/20261218T205302Z-p10-m2-empty-without-javascript.json) | The stdlib inert transform dropped the rows of tables that omit end tags, and the yardstick counted an escaped pipe as a lost cell (record `p10-tables-that-omit-end-tags`) |
| [p10-token-economics/20261218T203611Z-p10-m1-token-ratios-pages.json](p10-token-economics/20261218T203611Z-p10-m1-token-ratios-pages.json) | [p10-token-economics/20261218T205344Z-p10-m1-token-ratios-pages.json](p10-token-economics/20261218T205344Z-p10-m1-token-ratios-pages.json) | The stdlib inert transform dropped the rows of tables that omit end tags, and the yardstick counted an escaped pipe as a lost cell (record `p10-tables-that-omit-end-tags`) |
| [p10-token-economics/20261218T215919Z-p10-m7-judge-agreement.json](p10-token-economics/20261218T215919Z-p10-m7-judge-agreement.json) | [p10-token-economics/20261218T224714Z-p10-m7-judge-agreement.json](p10-token-economics/20261218T224714Z-p10-m7-judge-agreement.json) | Written before the operator's 40 blind grades were in; its other figures stand |

A note on P10's M6 record: its figure for visible code blocks kept by the stdlib transform (7,749 of 7,804) is a floor.
The 55 blocks not found are code inside block quotes on three pages. They are delivered, each line behind a quote
mark, and the yardstick does not look through the mark. P10's `m1-token-ratios-pages` records written before
22:10 on 18 Dec 2026 have bytes only: the gateway was not running, and no estimate was substituted. The later
`m1-token-ratios` record has the token counts.
