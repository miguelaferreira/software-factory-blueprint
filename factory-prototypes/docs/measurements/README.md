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
