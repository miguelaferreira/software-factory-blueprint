"""A FIDO2 security key (docs/decisions/0065).

Apple's OpenSSH has no built-in FIDO support, so this adapter uses an OpenSSH that has (Homebrew's, with libfido2)
and its `internal` provider. A key made with `-O verify-required` asks for the device's PIN or fingerprint as well as
a touch, and its signatures then carry the user-verification flag.

Not exercised by any automated test: it needs a device and a touch. M1 measures it if the operator has one.
"""

from __future__ import annotations

from pathlib import Path

from adapters.presence.secure_enclave.adapter import public_line, sign_with, version

SSH_KEYGEN = "/opt/homebrew/bin/ssh-keygen"
PROVIDER = "internal"


class Fido2Key:
    name = "fido2"

    def __init__(self, handle: Path, *, verify_required: bool = True, ssh_keygen: str = SSH_KEYGEN):
        self.handle, self.user_verification, self.ssh_keygen = Path(handle), verify_required, ssh_keygen
        self.key_type = self.public_key().split()[0] if Path(f"{handle}.pub").is_file() else "sk-ssh-ed25519@openssh.com"

    def public_key(self) -> str:
        return public_line(self.handle)

    def sign(self, message: bytes, namespace: str) -> str:
        return sign_with(self.ssh_keygen, PROVIDER, self.handle, message, namespace)

    def describe(self) -> dict:
        return {"provider": self.name, "key_type": self.key_type, "ssh_keygen": self.ssh_keygen, "sk_provider": PROVIDER,
                "openssh": version(self.ssh_keygen)}
