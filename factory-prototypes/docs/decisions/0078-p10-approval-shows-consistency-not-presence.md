# 0078 P10 source-list approval: what the signature shows

Date: 2026-12-19
Capability: operator approval of the source catalogue (Z0 to Z1), P10 scope
Slug: `p10-approval-shows-consistency-not-presence`
Corrects: `p10-host-fetcher-with-address-checks` point 8 and `p10-source-catalogue-and-frozen-corpus` point 4.
Review round 1, finding S3, brief K2.
Code (planned): `prototypes/p10-token-economics/src/p10/catalogue.py` (a named constant), `README.md`, a test

## Status

Adopted for P10. The code that signs and checks the approval is unchanged.

## Context

`approve_sources.py` signs the source list's hash with the key in `.factory/keys`. That is P1's run-manifest key:
an Ed25519 file with no passphrase, usable by any process running as the operator. The session that wrote the
list could have signed it. The earlier records say the fetcher's place on the host is "acceptable only because
every URL is on a list the operator read and signed". The signature does not show that.

## Options considered

| Option | Verdict |
|---|---|
| **Say what the signature shows, leave the code, and make the gap impossible to forget** | Chosen |
| Sign with a key that needs the operator's touch | Right, and it is what P18's presence keys are for. P10 must not touch P18's code, and P18 is not merged |
| A passphrase on the plain key | The build session runs in the operator's shell; a typed passphrase is no proof of who typed it |

## Decision

1. **What the approval shows:** that `sources.json` did not change between the moment something holding the
   operator key signed its hash and the moment the fetcher ran. It shows consistency. It does not show that a
   person approved the list.
2. **What P10's fetch actually rested on:** the operator ran the approval script in their own terminal on
   18 Dec 2026 and read its output, which this conversation's record shows and the signature does not. The fetcher
   being a host process is acceptable for P10 on that basis and no stronger one.
3. **Known gap, named in the README.** When P18 is merged, the approval becomes a P18 confirmation request: a
   factory setup change with a presence signature.
4. **A test that fails when the gap can be closed.** `catalogue.APPROVAL_KEY_KIND` names the kind of key the
   approval uses. A unit test passes while P18's verifier is absent from the checkout, and fails once it is present
   and the kind is still the plain operator key.

## Consequences

- After both branches merge, `make test` fails on that test until the approval is moved to a presence signature
  or a new record accepts the gap. That is the intent.
- Nothing about the corpus changes: it was fetched once from the list as signed.

## Re-evaluate when

P18 is on `main`.
