# P18 — Red Zone confirmation flow

**The question.** Can one operator confirm Red Zone changes fast enough that confirming
stays meaningful, with a signature that an agent cannot produce, cannot reuse and cannot
point at a change the operator did not see?

**Where it stands.** Everything that needs no touch is built and measured. The parts
that need the operator's finger (creating the key, M1, seeding the real state, M2) are
scripts the operator runs; until they have run, the answer to the presence question is a
design with its measurement script, not a finding. `make p18-operator` lists them.

It changes P14's gate runner and remote hook **in place** (how the gate store is
installed, what the runner checks before a gate run, what the hook checks on a merge) and
keeps P14's and P15's suites passing.

## Guesses tested

- **Presence (gates doc, "How the operator confirms").** "An agent that escapes its
  sandbox on the operator's machine still cannot sign, because it cannot press the
  button." True as far as it goes, and not enough: the agent can wait until the operator
  presses it for something else, because the prompt does not say what is being signed
  ([0068](../../docs/decisions/0068-signing-and-the-signatures-an-operator-did-not-mean.md)).
  M1 measures, per key kind, whether every signature needs a fresh touch. **Not measured
  yet: an operator step.**
- **`ssh-keygen -Y verify` checks presence.** It does not. Measured while writing
  [0065](../../docs/decisions/0065-operators-and-presence-keys.md): it answers "good" for
  a security-key signature whose user-presence flag is cleared. The verifier reads the
  flags itself.
- **Confirmation expiry: 7 days.** Policy in the Red Zone list. M2 informs it.
- **Rubber-stamp thresholds** ([0071](../../docs/decisions/0071-keeping-confirmations-meaningful.md)):
  3 of the last 5 confirmations under 30 s, or any weakening under 10 s. Guesses until M2.
- **A weakening can be shown as corpus cases that would now merge.** Yes, at the cost of
  a corpus replay per weakening request (M3).

## How it works

Decision records [0064](../../docs/decisions/0064-factory-state-repository-and-its-hook.md)
to [0071](../../docs/decisions/0071-keeping-confirmations-meaningful.md) were pushed
before the code.

- **Factory state repository** (0064): a bare repository with one branch and one writer.
  It holds the operator list, the Red Zone list, whole release trees, requests,
  confirmations, rejections, revocations, rollbacks and the pointer to the active
  release. Its hook carries a copy of the verifier and runs it on every push. Every
  reader walks the history from a pinned seed commit and gets no state at all if one
  commit fails.
- **Presence keys** (0065): only OpenSSH security-key types count
  (`sk-ecdsa-sha2-nistp256@openssh.com`, `sk-ssh-ed25519@openssh.com`). The verifier parses
  each signature for its flags and counter, requires user presence (and user verification
  where the key gives it), and lets `ssh-keygen` check the mathematics in the namespace
  `factory-confirmation`. Adapters: a Secure Enclave key through macOS's own OpenSSH, and
  a FIDO2 key.
- **Requests** (0066): a *core* that Z1 computes from the change and the base and that
  the verifier recomputes; *evidence* (the corpus replay, the suite); an *envelope*
  (dates, mode, the proposer's rationale, sanitised and capped). One canonical byte
  encoding. `request.txt` is plain ASCII: weakenings and what they let through first, the
  rationale last, prefixed, with anything that could hide text shown as a visible escape.
- **Differ** (0067): a direction for every field of the three policy files (106 fields,
  all with a rule, M5); everything else (tool configurations, locks, every byte of
  code) is compared whole and any change is a weakening. A weakening request carries a
  replay of the gate attack corpus against the candidate.
- **Signing** (0068): `confirm` shows the request and its short code, asks once, asks the
  key once, with ledger entries before and after. A weakening is signed by typing its
  code. `reject` is one action; expiry rejects by default.
- **Verify and apply** (0069): one verifier with four callers: apply, the gate runner's
  start check, the state hook and the protected remote's hook.
- **Rollback and revocation** (0070): an unsigned rollback only to a release that was
  active, is not revoked and rests on no key since found compromised, from the monitor's
  typed ledger signal.
- **Keeping confirmations meaningful** (0071): health findings from dwell times and
  volume; two signatures when two eligible operators exist; hand edits are requests; an
  emergency bypass that keeps the presence signature.

## What each layer stops, and does not

| Layer | Kind | Stops | Does not stop |
|---|---|---|---|
| Presence signature | security | A confirmation made by software alone, in bulk, or while the operator is away | One mistaken touch: a prompt raced, or a request the attacker wrote, signed by a touch meant for another (0068) |
| Verifier, given the seed | security | Forged, reused, edited, expired, re-encoded and under-signed confirmations; a request Z1 would not have built | Evidence that lies: the replay result is Z1's word (gap G3) |
| State hook on a real host | security | History rewrites, deleted records, a pointer or list changed without a confirmation, backdated commits | On the local stand-in: anything a process with the operator's rights can replace (gap G2) |
| Runner start check | consistency | `make` with an edited store, an edit of the installed store, a checkout that is not the release | A process that edits the runner too (gap G1) |
| Remote hook on a real host | security for what it sees | A merge labelled with an unconfirmed gate set; a state it does not accept | A merge that lies about the gate set that ran (gap G1). Only a referee that reruns the gates on the host closes it (L2) |
| State writer's signature, the ledger, caches, local pins | consistency | Accidents and honest mistakes | Anyone who can write those files |

## How to run

    make p18             # everything that needs no touch
    make p18-unit        # host-only: the pure parts, the flow, corpus cases 22-31 and the controls without a sandbox
    make p18-corpus      # the same corpus and controls with real cells (RUNTIME=apple-container|podman)
    make p18-replay      # one real corpus replay against a weakened candidate
    make p18-measure     # M3 to M5 and the core size
    make p18-operator    # the operator steps, listed; each is a script with a dry run (DRY=1)

Day to day: `make p18-request` builds a request from the tree in this checkout (a hand
edit goes the same way), `python -m p18.cli confirm <code> --operator <id> --key <handle>`
signs it, and the gate store is installed from the confirmed release. `make` never
installs the prototype folder's `gate-store/`.

## Results

To be completed with the runs of this branch: the corpus table, M3 to M5, the core
size, and M1 and M2 once the operator has run them.
