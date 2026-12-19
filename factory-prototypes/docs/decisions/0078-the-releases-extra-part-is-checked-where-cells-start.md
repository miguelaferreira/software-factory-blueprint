# 0078 The release's `extra/` part is checked where agent cells start

Date: 2026-12-19
Capability: verify at every reader (Z1), P18 review round 1, finding V4
Amends: 0069 (who checks what against the active release)
Code (planned): `shared/factory/orchestrator.py`, `prototypes/p18-confirmation-flow/src/p18/{active,release,build}.py`,
`prototypes/p14-gate-core/src/p14/session.py`, the P1 suite's set-up, `prototypes/p18-confirmation-flow/tests/attacks.py`

## Status

Adopted for P18. Written before the code.

## Context

A release tree holds three parts: `store/`, `runner/` and `extra/`. `extra/` is P1's containment: the cell image's
recipe and locks, the in-cell guard, the broker, the gateway, the host firewall script, the agent adapters and the host
scripts. Changing any of it takes a confirmed request. But the gate-set version covers `store/` and `runner/` only, so
the runner's start check and the remote's hook cannot see `extra/`, and the control plane starts agent cells from the
checkout without asking. An edit to `shared/factory/broker.py` or `shared/cell/` takes effect with no request.
`images.json` is always `{}`: no built image is bound to a release.

## Options considered

| Option | For | Against |
|---|---|---|
| **A start check in the control plane, on the hash of `extra/`** | The reader that uses `extra/` checks it, as the runner checks its own part | Consistency only: the check is in the code it checks |
| Put `extra/` in the gate-set version | One number | Every gate result, cache and merge trailer would change with a host script; the remote's hook does not use `extra/` |
| Record built image digests in `images.json` and check them at cell start | Binds the bytes that run, not the recipe | A digest exists only after a build on one runtime on one machine; the release would have to be rebuilt after its images, and the two runtimes give different digests |

## Decision

1. **`release.extra_version`** is a hash over the names and hashes of a tree's `extra/` files, computed like the
   gate-set version.
2. **The control plane asks before any agent cell starts.** `ControlPlaneConfig` takes a release check. `ControlPlane.run`
   calls it before it creates anything for the run. If the checkout's `extra/` does not hash to the active release's,
   or the state does not verify, the run is refused with `extra-not-confirmed` and no cell, network or workspace is
   made. A control plane with no check configured refuses too: there is no unchecked mode.
3. **Every suite that starts cells gives the control plane a state**: a test state seeded from the tree under test, as
   P14's session does for the gate store. P1's suite included.
4. **Images are bound through their recipes, not their digests.** The cell image and the gate image are tagged by the
   hash of their recipe and inputs, which are in the release. `images.json` stays empty and the README says what that
   leaves open: a registry or a local image store that serves other bytes under the right tag is not seen.
5. **Corpus case 22 gets a row:** `shared/factory/broker.py` edited in the checkout, then a task started. No cell
   starts.

## Consequences

- This is consistency, like the runner's start check: it stops an edit by mistake and an edit by something that cannot
  also edit the orchestrator. A process with the operator's rights edits both. The layer table says so.
- Editing anything under `extra/` in a checkout stops agent cells until a request for it is confirmed, as editing the
  runner already stops the gates (0072 point 5).
- P1's suite now needs a seeded test state before its first cell.

## Re-evaluate when

- Image builds are reproducible across the two runtimes: digests can then be part of a release.
- The control plane runs on a host the operator's account cannot write (L2): the check becomes security.
