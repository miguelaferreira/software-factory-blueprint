# 0090 Confirmations are signed by security-key type keys; the verifier reads the presence flags itself

Date: 2026-12-18
Capability: operator identity and user presence (Z0), P18 step 2
Code (planned): `adapters/presence/interface.py`, `adapters/presence/secure_enclave/adapter.py`,
`adapters/presence/fido2/adapter.py`, `prototypes/p18-confirmation-flow/src/p18/sshsig.py`, `host/p18/`,
`host/operator-key-loss.md`, `prototypes/p18-confirmation-flow/tests/presence_keys.py` (test keys)
Relates to: 0004 (which left key identity to this design), 0029 (the merge key, which must never count here)

## Status

Adopted for P18, provisionally: M1 has not run yet. The key kind stands only if M1 shows a fresh touch for every
signature. Written before the code.

## Context

A confirmation must be a signature that a process with the operator's user rights cannot produce. A key file cannot give
that (0004, 0029: whoever has the disk signs). The reference machine is a MacBook Pro (Mac14,5) with Touch ID, macOS
27.2.1. It has two OpenSSH installs: Apple's `/usr/bin/ssh-keygen` (10.5p1) and Homebrew's (10.6p2), which is first on
`PATH` and is what the factory's code has been calling.

Measured while writing this record, with a throwaway software key built by hand:

- `ssh-keygen -Y verify` (both installs) answers "Good signature" for a security-key signature whose user-presence flag
  is **cleared** (flags `0x00`). It prints the flags and counter only as debug output. sshd enforces presence at login;
  `-Y verify` does not. So a verifier that trusts `ssh-keygen`'s exit code does not check presence.
- The flags and the counter are inside the signed data, so a valid signature proves the signer's device stated them.
- A wrong namespace is refused by `ssh-keygen` itself.

## Options considered

| Option | Presence the verifier can see | Install | Verdict |
|---|---|---|---|
| Plain key file (0004's kind), or a key in the OS keychain | None. The signature has no flags | None | The baseline. Refused by type |
| A third-party agent that asks for Touch ID (a password manager's agent, Secretive) | None: the key type is plain `ed25519` or `ecdsa`, so the signature says nothing about a touch. The agent decides when to ask, and may approve for a period | An app | Refused by type. Presence that the verifier cannot read is a promise by local software |
| **Secure Enclave key through macOS's own OpenSSH**: `sc_auth create-ctk-identity -k p-256-ne -t bio`, provider `/usr/lib/ssh-keychain.dylib`, key type `sk-ecdsa-sha2-nistp256@openssh.com` | Flags and counter in every signature; biometric match in the enclave | None. Binary and provider are on the sealed system volume | Chosen as the first kind, pending M1 |
| **FIDO2 security key** (`sk-ssh-ed25519@openssh.com` or `sk-ecdsa`) | Flags and counter; a touch on the device; a PIN or fingerprint with `verify-required` | Apple's OpenSSH has no built-in FIDO support and needs a provider library; Homebrew's has one (libfido2) | Accepted as a second kind. It survives the loss of the machine and has attestation |
| WebAuthn signatures (`webauthn-sk-ecdsa-sha2-nistp256@openssh.com`) | Yes, with a different signature layout | A browser | Refused in P18: the verifier parses only what it has tests for |

## Decision

1. **Accepted key types:** `sk-ecdsa-sha2-nistp256@openssh.com` and `sk-ssh-ed25519@openssh.com`, and nothing else. The
   type is read from the public key in the operator list and from the signature; they must agree.
2. **The verifier parses the signature itself** (`sshsig.py`, stdlib): namespace, hash algorithm, key blob, signature
   type, flags, counter. It requires the user-presence flag (`0x01`) always, and the user-verification flag (`0x04`) for
   every key whose list entry says `user_verification: true` (a Secure Enclave key made with `-t bio`, a FIDO2 key made
   with `verify-required`). Then `ssh-keygen -Y verify` checks the mathematics against an allowed-signers file the
   verifier writes from the list. Both must pass. The counter is recorded, and where the entry says
   `counter: monotonic` it must be higher than that key's last accepted counter. Whether a Secure Enclave key counts at
   all is M1's to say.
3. **Namespace `factory-confirmation`.** A signature in 0004's `factory-run-manifest`, in `git`, or in any other
   namespace is refused, by `ssh-keygen` and by the parser.
4. **The operator list** (`operators.json`): per operator an id, a name, the Red Zone categories the operator may
   confirm, and keys. Per key: the public key, its type, its provider, `user_verification`, `counter`, the date and the
   request that enrolled it, and a status (`active`, or retired as `rotated`, `lost` or `compromised`). A key signs only
   confirmations; an operator does not also use it for commits or logins.
5. **What binds a key to a person.** Not the key: Apple gives no attestation for a Secure Enclave key, and a software
   key can claim the security-key type and set any flags (the test keys do exactly that). The binding is the list
   entry, and an entry exists only because (a) the operator put it in the seed by hand, or (b) listed operators
   confirmed an operator-list request that showed the new key's fingerprint as a weakening. The enrolment script prints
   the fingerprint when the key is made; the operator compares it with the request before signing. For a FIDO2 key the
   attestation written at enrolment is stored with the entry. P18 does not check its chain (no X.509 in the stdlib).
6. **What an escaped process could enrol in an operator's place:**
   - at the seed: swap the public key before the operator commits. Stopped only by the operator comparing the
     fingerprint in the seed commit with the one the key script printed, and by the seed hash on paper;
   - later: a software key under an operator's name. Needs a confirmed operator-list request, so presence signatures.
     The request shows "new key for operator X" first, with the fingerprint;
   - a hardware key the attacker holds. The same request, the same check. The verifier cannot tell the difference
     between two valid keys. The operators can.
7. **Key loss, one operator** (`host/operator-key-loss.md`, tested as a dry run against a test state repository). An
   operator should enrol two keys (the Secure Enclave key and a FIDO2 key kept elsewhere). Losing one is then an
   ordinary operator-list request signed with the other. With every key lost nothing can sign, so the procedure is a
   new seed: a first commit by hand that names the old tip it replaces and carries over the active release, then every
   reader's pin is changed by the operator. No agent can do either on a real host (0089 point 5).
8. **Test keys.** `tests/presence_keys.py` builds `sk-ecdsa` keys and signatures with the system `openssl` and chooses
   the flags and counter. They verify with the real `ssh-keygen`. They exist only in the test tree and are listed only
   in test operator lists of test state repositories. The verifier has no branch for them: a test key of a plain type,
   or a test signature without the presence flag, is refused by the same code as a real one.

## Consequences

- The verifier's "this key carries presence" means "its type has flags and the flags are set". That a listed key lives
  in hardware is the operators' statement, made at enrolment. This is the trust step the brief asks to be named.
- The signing itself must use Apple's binary and provider by absolute path for a Secure Enclave key. Verification works
  with either install.
- OpenSSH's `sk-dummy` provider was considered for test keys and dropped: it needs a download and a C build in Z1, and
  it cannot clear the presence flag, which corpus case 23 needs.

## Re-evaluate when

M1 shows a reuse window or a signature without a touch (then this record is superseded, not patched); Apple ships
attestation for Secure Enclave keys; a second operator's machine has no Touch ID.
