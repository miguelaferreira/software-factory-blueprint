"""Test keys that look like presence keys (0090 point 8). Test tree only.

A real presence key lives in a Secure Enclave or a FIDO2 device and sets the user-presence flag when it is touched. A
test cannot touch, so these keys are P-256 keys made with the system `openssl`, and the signatures are assembled here in
OpenSSH's `sk-ecdsa` layout with whatever flags and counter the test chooses. The real `ssh-keygen` verifies them. The
verifier has no branch for them: they count only because a test operator list in a test state repository names them,
and a signature made here with the presence flag cleared is refused by the same code that would refuse a real one.
"""

from __future__ import annotations

import base64
import hashlib
import struct
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

OPENSSL = "/usr/bin/openssl"
KEY_TYPE = b"sk-ecdsa-sha2-nistp256@openssh.com"
APPLICATION = b"ssh:"
NAMESPACE = "factory-confirmation"
USER_PRESENT, USER_VERIFIED = 0x01, 0x04
BEGIN, END = "-----BEGIN SSH SIGNATURE-----", "-----END SSH SIGNATURE-----"


def _string(data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + data


def _mpint(number: int) -> bytes:
    return _string(number.to_bytes((number.bit_length() + 8) // 8, "big") if number else b"")


def _der_integers(der: bytes) -> tuple[int, int]:
    assert der[0] == 0x30 and der[1] < 0x80, "a P-256 signature fits a short DER length"
    at, found = 2, []
    for _ in range(2):
        assert der[at] == 0x02
        length = der[at + 1]
        found.append(int.from_bytes(der[at + 2:at + 2 + length], "big"))
        at += 2 + length
    return found[0], found[1]


def armor(blob: bytes) -> str:
    text = base64.b64encode(blob).decode()
    return BEGIN + "\n" + "\n".join(text[i:i + 70] for i in range(0, len(text), 70)) + "\n" + END + "\n"


@dataclass
class TestKey:
    __test__ = False  # not a pytest class

    pem: Path
    blob: bytes
    counter: int = field(default=0)

    @classmethod
    def generate(cls, folder: Path, name: str) -> "TestKey":
        folder.mkdir(parents=True, exist_ok=True)
        pem = folder / f"{name}.pem"
        subprocess.run([OPENSSL, "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(pem)], check=True, capture_output=True)
        der = subprocess.run([OPENSSL, "ec", "-in", str(pem), "-pubout", "-outform", "DER"], check=True, capture_output=True).stdout
        point = der[-65:]
        assert point[0] == 4
        return cls(pem, _string(KEY_TYPE) + _string(b"nistp256") + _string(point) + _string(APPLICATION))

    @property
    def public_key(self) -> str:
        return f"{KEY_TYPE.decode()} {base64.b64encode(self.blob).decode()}"

    @property
    def fingerprint(self) -> str:
        return "SHA256:" + base64.b64encode(hashlib.sha256(self.blob).digest()).decode().rstrip("=")

    def sign(self, message: bytes, *, flags: int = USER_PRESENT | USER_VERIFIED, counter: int | None = None,
             namespace: str = NAMESPACE, key_type: bytes = KEY_TYPE) -> str:
        """An armored SSH signature over `message`, saying what `flags` and `counter` say."""
        if counter is None:
            self.counter += 1
            counter = self.counter
        digest = hashlib.sha512(message).digest()
        signed = b"SSHSIG" + _string(namespace.encode()) + _string(b"") + _string(b"sha512") + _string(digest)
        data = hashlib.sha256(APPLICATION).digest() + bytes([flags]) + struct.pack(">I", counter) + hashlib.sha256(signed).digest()
        der = subprocess.run([OPENSSL, "dgst", "-sha256", "-sign", str(self.pem)], input=data, check=True, capture_output=True).stdout
        r, s = _der_integers(der)
        signature = _string(key_type) + _string(_mpint(r) + _mpint(s)) + bytes([flags]) + struct.pack(">I", counter)
        return armor(b"SSHSIG" + struct.pack(">I", 1) + _string(self.blob) + _string(namespace.encode()) + _string(b"")
                     + _string(b"sha512") + _string(signature))


def plain_key(folder: Path, name: str) -> tuple[Path, str]:
    """An ordinary Ed25519 key file (0004's kind): the baseline the verifier must refuse. (private path, public line)."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", str(path)], check=True, capture_output=True,
                   stdin=subprocess.DEVNULL)
    return path, " ".join(path.with_suffix(".pub").read_text().split()[:2])


def plain_sign(private: Path, message: bytes, namespace: str = NAMESPACE) -> str:
    return subprocess.run(["ssh-keygen", "-Y", "sign", "-q", "-f", str(private), "-n", namespace], input=message, check=True,
                          capture_output=True, env={"PATH": "/usr/bin:/bin"}).stdout.decode()


class TestPresenceKey:
    """A test key behind the presence-key interface, so `confirm` and `sign_request` run as they do for a real key. The
    touch is the test calling `sign`."""

    __test__ = False
    name = "test-openssl"
    key_type = KEY_TYPE.decode()
    user_verification = True

    def __init__(self, key: TestKey, *, flags: int = USER_PRESENT | USER_VERIFIED):
        self.key, self.flags, self.asked = key, flags, 0

    def public_key(self) -> str:
        return self.key.public_key

    def sign(self, message: bytes, namespace: str) -> str:
        self.asked += 1
        return self.key.sign(message, flags=self.flags, namespace=namespace)

    def describe(self) -> dict:
        return {"provider": self.name, "key_type": self.key_type}
