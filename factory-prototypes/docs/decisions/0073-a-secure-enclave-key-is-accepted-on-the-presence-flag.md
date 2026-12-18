# 0073 A Secure Enclave key is accepted on the presence flag; that a finger is needed rests on enrolment

Date: 2026-12-18
Capability: operator identity and user presence (Z0), P18 step 2, after M1
Supersedes: 0065 point 2, for Secure Enclave keys only (the user-verification flag). Confirms 0065 as the key kind.
Decided by: the operator (Miguel), on M1's result, between this and requiring a FIDO2 key
Code (planned): `adapters/presence/secure_enclave/adapter.py`, `prototypes/p18-confirmation-flow/src/p18/{seed,m1}.py`,
`host/p18/{create-presence-key,seed-state,m1-unprotected-probe}.sh`

## Status

Adopted for P18. Written before the code. Point 4's probe is an operator step and has not run.

## Context

0065 chose a Secure Enclave key made with `sc_auth create-ctk-identity -k p-256-ne -t bio` as the first key kind,
provisionally, and expected its signatures to carry the user-verification flag (`0x04`). The adapter and the seed
therefore list such a key with `user_verification: true`.

M1 ran on 2026-12-18 with one such key (record `20261218T202611Z-m1-presence-secure-enclave.json`, Apple's
OpenSSH_10.5p1, `/usr/lib/ssh-keychain.dylib`, macOS 27.2.1):

- no signature came without a fresh touch: not at once after a touch, not ten seconds later, not through a loaded
  `ssh-agent` (three tries, 8 s each). The run of 20 signed 20 of 20; the operator did not count the touches;
- every one of the 22 signatures carries flags `0x21`: user presence set, **user verification not set**;
- **the counter is 1 on every signature**;
- whether a process outside the GUI session can get a signature was not measured (the launchd job did not load), and
  the operator could not say what the prompt showed.

So as 0065 and the code stand, every confirmation by this key is refused with `no-user-verification`.

`0x21` is, in OpenSSH's `sk-api.h`, `SSH_SK_RESIDENT_KEY | SSH_SK_USER_PRESENCE_REQD`: the flags a key is *created*
with. Together with a counter that never moves, this reads as the provider echoing how the key was made, not the
enclave reporting what happened at this signature. That is an inference from the values, not a measurement.

## Options considered

| Option | What vouches for the finger | Cost | Verdict |
|---|---|---|---|
| **List Secure Enclave keys with `user_verification: false`; the verifier asks them for the presence flag only** | The enclave's rule on the key, set at creation, and an honest enrolment. Nothing the verifier reads | None for the operator: the measured key works. The verifier's presence check becomes a check on the key | Chosen |
| Keep the user-verification rule; a confirming key must be a FIDO2 key made with `verify-required` | The token, per signature, in flags the verifier reads | A hardware key; Homebrew's OpenSSH and provider, which are files the operator's user can replace; a PIN at every confirmation; no measurement yet | Not chosen now. Still accepted as a second kind (0065) |
| Have the verifier skip the flags for this provider and treat the key as a plain key | Nothing | None | Refused: the key type and the presence flag still separate these keys from every key file on the disk (0065 point 1, corpus case 23) |

## Decision

1. **A Secure Enclave key is listed with `user_verification: false` and `counter: none`.** The verifier requires the
   user-presence flag from it and nothing more. The adapter says so, and the seed takes the value from the adapter.
2. **What the verifier's check means for this key kind, stated exactly.** It shows that a listed key of a security-key
   type signed this request in this namespace. It does not show that a finger was on the sensor. That a finger is needed
   is the enclave's rule on the key, fixed when the key was made with `-t bio`, and M1 is the evidence that the rule
   holds on this machine. For this key kind the verifier's presence check is **consistency, not security**.
3. **Enrolment evidence (consistency).** `create-presence-key.sh` reads the identity back from
   `sc_auth list-ctk-identities`, stops unless its protection is `bio`, and writes that line to
   `<handle>.enrolment` beside the handle. `seed-state.sh` prints the line and refuses to seed a Secure Enclave key
   that has none or whose line does not say `bio`. Both are local files written by local scripts: they catch a mistake,
   not a process with the operator's rights.
4. **A probe turns the inference into a measurement** (`host/p18/m1-unprotected-probe.sh`, an operator step). It makes
   a second enclave key with `-t none` under its own label, signs once, records the flags and the counter in a signed
   measurement record, and deletes that key. If its signature also reads `0x21`, the flags carry nothing about the
   finger and point 2 stands as written. If it reads differently, the verifier can tell the two apart and this record
   is revisited.
5. **A FIDO2 key keeps `user_verification: true`.** Nothing about it is measured yet.
6. **M1's script says "not tested" when the background job cannot be loaded.** The first record says `tested: yes`
   for a job that never started; a signed record is not edited, so the README carries the correction.

Not changed: the accepted key types, the namespace, and what binds a key to a person (0065 points 1, 3, 5 and 6).

## Consequences

- An enclave key made without protection, enrolled by mistake or by a swap at enrolment, would pass the verifier with
  no touch at all (if the inference holds). The defences are the ones 0065 point 6 already names: the operator compares
  the fingerprint, and now also sees the protection line. A hook on a real host cannot see either.
- A swap at enrolment was already enough under 0065: a software key can claim the type and set any flag. This record
  adds no new way in; it removes a check that was believed to do more than it does.
- With `counter: none` a repeated counter is not refused for this key. A replayed confirmation is stopped by the request
  hash, the base and the applied record (corpus case 24), as before.
- The layer table's first row changes: "presence signature" is security only as far as the enclave's rule and the
  enrolment hold.
- The adapter is runner code, so the gate-set version changes: M2's replays are prepared again and every suite is run
  again from the new commit.
- Still unmeasured: a process outside the GUI session, an SSH session, and whether the prompt says what is being
  signed (0068).

## Re-evaluate when

The probe's signature differs from the protected key's; Apple's provider starts reporting user verification or a
moving counter; a FIDO2 key has been through M1; a second operator enrols a key on a machine nobody else has seen.
