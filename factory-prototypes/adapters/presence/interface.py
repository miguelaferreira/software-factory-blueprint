"""Presence key contract (capability: a signature that needs the operator's touch; 0065).

A presence key signs a message in a namespace and states, inside the signed data, that a person was present. The
verifier never takes an adapter's word for that: it reads the flags from the signature (p18/sshsig.py). An adapter only
knows how to ask one kind of key to sign.
"""

from __future__ import annotations

from typing import Protocol


class PresenceUnavailable(RuntimeError):
    """The key could not sign: no touch, no device, a refused prompt, a missing provider."""


class PresenceKey(Protocol):
    name: str  # the `provider` an operator-list entry records
    key_type: str
    user_verification: bool  # whether signatures of this key kind carry the user-verification flag

    def public_key(self) -> str:
        """The OpenSSH public key line (type and base64 blob)."""
        ...

    def sign(self, message: bytes, namespace: str) -> str:
        """An armored SSH signature over `message`. Asks for the operator's touch; raises PresenceUnavailable."""
        ...

    def describe(self) -> dict:
        """The binary, provider and versions, for a measurement's conditions."""
        ...
