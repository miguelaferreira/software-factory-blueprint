# 0004 Run manifest signing: ssh-keygen -Y with Ed25519

Date: 2026-12-14
Capability: run attestation at L1 (signed run manifest)
Code: `shared/factory/manifest.py`, `shared/factory/verify.py`

## Status

Adopted for P1.

## Context

At L1 a run manifest is evidence of what ran and under which conditions, not
proof that the machine is trustworthy (evaluation procedure, 14 Dec). It must
be signed by the operator and verifiable by anyone with the repository.

## Options considered

| Option | Install | Notes |
|---|---|---|
| `ssh-keygen -Y sign` (OpenSSH) | Built into macOS | Ed25519, namespaced signatures, `allowed_signers` file |
| minisign | Extra binary | Small and simple; not installed |
| cosign / Sigstore | Extra binary; keyless needs an online identity | Best for artifacts at L2 and L3 |
| GPG | Extra install | Heavy key management |

## Decision

`ssh-keygen -Y sign -n factory-run-manifest` with a per-operator Ed25519 key
in `.factory/keys` (never committed). Each recorded manifest carries the
operator's public key and fingerprint, and `make verify` checks every
signature.

## Consequences

- The ssh-keygen call runs with `SSH_AUTH_SOCK` removed and stdin closed. On
  the reference machine an SSH agent (a password manager) otherwise
  intercepted the call and waited for a prompt.
- A manifest's public key proves consistency, not identity. Binding keys to
  operators belongs in the Red Zone confirmation design.
- Exit path: the manifest is plain JSON; any signer can sign the same bytes.

## Re-evaluate when

L2 (remote attestation needed); operators need key identity bound to a
directory; cosign keyless becomes the factory standard for artifacts.
