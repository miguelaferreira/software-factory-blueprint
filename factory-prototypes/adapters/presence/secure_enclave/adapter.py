"""A Secure Enclave key through macOS's own OpenSSH (docs/decisions/0090).

The key is made by the operator with `sc_auth create-ctk-identity -k p-256-ne -t bio` and its handle is exported with
`ssh-keygen -w /usr/lib/ssh-keychain.dylib -K` (host/p18/create-presence-key.sh). The handle file is not a secret: the
private key never leaves the enclave. Signing calls Apple's binary and Apple's provider by absolute path, both on the
sealed system volume, with no agent and stdin closed (0093 point 6).

What M1 measured (2026-12-18, 0098): no signature without a fresh touch, flags `0x21` on every signature (user presence
set, user verification NOT set) and a counter that stays at 1. So the verifier can ask this key kind for the presence
flag only, and that a finger is needed rests on how the key was made. The key script writes the identity's line from
`sc_auth list-ctk-identities -t ssh` beside the handle (`<handle>.enrolment`); `enrolment` and `protected` read it.
That file is consistency, not security: a local file written by a local script.

Not exercised by any automated test: it needs a finger.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

from adapters.presence.interface import PresenceUnavailable

SSH_KEYGEN = "/usr/bin/ssh-keygen"
PROVIDER = "/usr/lib/ssh-keychain.dylib"
SIGN_TIMEOUT_S = 120  # how long the Touch ID sheet may wait for the operator
ENROLMENT_SUFFIX = ".enrolment"
PROTECTION_BIO, PROTECTION_NONE = "bio", "none"


def sign_with(ssh_keygen: str, provider: str, handle: Path, message: bytes, namespace: str) -> str:
    """`ssh-keygen -Y sign` over a file, with a security-key provider, no agent and no stdin."""
    env = {"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/nonexistent"), "LC_ALL": "C", "SSH_SK_PROVIDER": provider,
           "USER": os.environ.get("USER", ""), "LOGNAME": os.environ.get("LOGNAME", "")}
    with tempfile.TemporaryDirectory(prefix="factory-sign-") as tmp:
        target = Path(tmp) / "message"
        target.write_bytes(message)
        try:
            proc = subprocess.run([ssh_keygen, "-Y", "sign", "-q", "-f", str(handle), "-n", namespace, str(target)],
                                  capture_output=True, stdin=subprocess.DEVNULL, env=env, timeout=SIGN_TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PresenceUnavailable(f"no signature: {exc}") from exc
        signature = Path(f"{target}.sig")
        if proc.returncode != 0 or not signature.is_file():
            raise PresenceUnavailable(f"no signature: {proc.stderr.decode(errors='replace').strip()[:300]}")
        return signature.read_text()


def public_line(handle: Path) -> str:
    return " ".join(Path(f"{handle}.pub").read_text().split()[:2])


def enrolment(handle: Path) -> str:
    """The identity's line as the key script saved it when the key was made; "" if there is none."""
    path = Path(f"{handle}{ENROLMENT_SUFFIX}")
    return path.read_text().strip() if path.is_file() else ""


def protected(line: str, fingerprint: str) -> bool:
    """Whether an enrolment line is this key's and says the enclave asks for a fingerprint. The line's columns are
    `sc_auth list-ctk-identities -t ssh`'s: key type, the key's SSH fingerprint, protection, label, ..."""
    fields = line.split()
    return len(fields) >= 3 and fields[1] == fingerprint and fields[2] == PROTECTION_BIO


def version(binary: str) -> str:
    try:
        return subprocess.run([binary.replace("ssh-keygen", "ssh"), "-V"], capture_output=True, text=True, timeout=10).stderr.strip()
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


class SecureEnclaveKey:
    name = "secure-enclave"
    key_type = "sk-ecdsa-sha2-nistp256@openssh.com"
    user_verification = False  # M1: its signatures never carry the user-verification flag, whatever the protection (0098)

    def __init__(self, handle: Path):
        self.handle = Path(handle)

    def public_key(self) -> str:
        return public_line(self.handle)

    def sign(self, message: bytes, namespace: str) -> str:
        return sign_with(SSH_KEYGEN, PROVIDER, self.handle, message, namespace)

    def describe(self) -> dict:
        return {"provider": self.name, "key_type": self.key_type, "ssh_keygen": SSH_KEYGEN, "sk_provider": PROVIDER,
                "openssh": version(SSH_KEYGEN)}
