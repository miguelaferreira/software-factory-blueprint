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
- P10 keeps its records under [p10-token-economics/](p10-token-economics/): one signed record per measurement (M1 to M7, core size), tagged with the corpus manifest hash, the transforms and the models

## Superseded records

Records are never edited. Where a later record replaces one, it is noted here.

| Record | Superseded by | Why |
|---|---|---|
| [p15-test-integrity/20261218T110733Z-p15-m5-m7.json](p15-test-integrity/20261218T110733Z-p15-m5-m7.json) (M5 part) | [p15-test-integrity/20261218T113105Z-p15-m5-0059.json](p15-test-integrity/20261218T113105Z-p15-m5-0059.json) | Written at a dirty tree, under 0049's sibling rule; M5 was re-judged under 0059 at a clean commit. Its step-9 (M7) rows stand |
| [p15-test-integrity/20261218T110439Z-real-agents-apple-container.json](p15-test-integrity/20261218T110439Z-real-agents-apple-container.json) (step 10 rows) | the same | Its step-10 driver read the scripted agent's `candidates/` folder, so it judged nothing (every row `produced: false`) |
