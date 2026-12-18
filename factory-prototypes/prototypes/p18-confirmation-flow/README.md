# P18 — Red Zone confirmation flow

**The question.** Can one operator confirm Red Zone changes fast enough that confirming
stays meaningful, with a signature that an agent cannot produce, cannot reuse and cannot
point at a change the operator did not see?

Work in progress on branch `p18-confirmation-flow`. Decision records
[0064](../../docs/decisions/0064-factory-state-repository-and-its-hook.md) to
[0071](../../docs/decisions/0071-keeping-confirmations-meaningful.md) were pushed before
the code. This file is completed with the measurements when the build is done.

## Guesses tested

- **Presence (gates doc, "How the operator confirms").** "An agent that escapes its
  sandbox still cannot sign, because it cannot press the button." M1 measures, per key
  kind, whether every signature needs a fresh touch.
- **Confirmation expiry: 7 days.** Policy in the Red Zone list; M2 informs it.
- **Rubber-stamp thresholds** (0071): guesses until M2.

## How to run

    make p18           # everything that needs no touch
    make p18-operator  # the operator steps (keys, M1, the seed, M2): scripts the operator runs
