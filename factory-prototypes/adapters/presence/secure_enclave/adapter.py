"""A Secure Enclave key through macOS's own OpenSSH (docs/decisions/0065).

The key is made by the operator with `sc_auth create-ctk-identity -k p-256-ne -t bio` and its handle is exported with
`ssh-keygen -w /usr/lib/ssh-keychain.dylib -K` (host/p18/create-presence-key.sh). The handle file is not a secret: the
private key never leaves the enclave, and every signature needs a biometric match there. Signing calls Apple's binary
and Apple's provider by absolute path, both on the sealed system volume, with no agent and stdin closed (0068 point 6).

Not exercised by any automated test: it needs a finger. M1 is where it is measured.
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


def version(binary: str) -> str:
    try:
        return subprocess.run([binary.replace("ssh-keygen", "ssh"), "-V"], capture_output=True, text=True, timeout=10).stderr.strip()
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


class SecureEnclaveKey:
    name = "secure-enclave"
    key_type = "sk-ecdsa-sha2-nistp256@openssh.com"
    user_verification = True  # made with `-t bio`: the enclave matches a fingerprint for every signature

    def __init__(self, handle: Path):
        self.handle = Path(handle)

    def public_key(self) -> str:
        return public_line(self.handle)

    def sign(self, message: bytes, namespace: str) -> str:
        return sign_with(SSH_KEYGEN, PROVIDER, self.handle, message, namespace)

    def describe(self) -> dict:
        return {"provider": self.name, "key_type": self.key_type, "ssh_keygen": SSH_KEYGEN, "sk_provider": PROVIDER,
                "openssh": version(SSH_KEYGEN)}
