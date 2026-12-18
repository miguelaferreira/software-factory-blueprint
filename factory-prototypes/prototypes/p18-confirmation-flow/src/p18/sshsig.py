"""Read an OpenSSH signature and say whether it carries user presence (0065).

`ssh-keygen -Y verify` checks the mathematics and the namespace, and answers "good" for a security-key signature whose
user-presence flag is cleared (measured, 0065). So this module parses the signature itself: key type, namespace, flags
and counter. The flags and the counter are inside the signed data, so a signature that verifies proves the signer's
device stated them. Both checks must pass: the parse here, and `ssh-keygen` for the mathematics.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import struct
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from p18 import codes

NAMESPACE = "factory-confirmation"
SK_ECDSA, SK_ED25519 = "sk-ecdsa-sha2-nistp256@openssh.com", "sk-ssh-ed25519@openssh.com"
PRESENCE_KEY_TYPES = (SK_ECDSA, SK_ED25519)  # the only types whose signatures say anything about a touch
FLAG_USER_PRESENCE, FLAG_USER_VERIFICATION = 0x01, 0x04
MAGIC = b"SSHSIG"
BEGIN, END = "-----BEGIN SSH SIGNATURE-----", "-----END SSH SIGNATURE-----"
HASHES = ("sha256", "sha512")
SYSTEM_SSH_KEYGEN = "/usr/bin/ssh-keygen"  # on macOS's sealed system volume; else the one on PATH
VERIFY_TIMEOUT_S = 30
MAX_SIGNATURE_BYTES = 16384


class BadSignature(ValueError):
    """Why a signature does not count. `code` is stable and machine readable."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


@dataclass(frozen=True)
class Signature:
    key_type: str
    key_blob: bytes
    namespace: str
    hash_algorithm: str
    signature_type: str
    flags: int
    counter: int

    @property
    def fingerprint(self) -> str:
        return fingerprint(self.key_blob)

    @property
    def user_present(self) -> bool:
        return bool(self.flags & FLAG_USER_PRESENCE)

    @property
    def user_verified(self) -> bool:
        return bool(self.flags & FLAG_USER_VERIFICATION)


class _Reader:
    def __init__(self, data: bytes):
        self.data, self.at = data, 0

    def take(self, count: int) -> bytes:
        if count < 0 or self.at + count > len(self.data):
            raise BadSignature(codes.SIGNATURE_MALFORMED, "a field runs past the end")
        chunk = self.data[self.at:self.at + count]
        self.at += count
        return chunk

    def u32(self) -> int:
        return struct.unpack(">I", self.take(4))[0]

    def string(self) -> bytes:
        return self.take(self.u32())

    @property
    def done(self) -> bool:
        return self.at == len(self.data)


def fingerprint(key_blob: bytes) -> str:
    return "SHA256:" + base64.b64encode(hashlib.sha256(key_blob).digest()).decode().rstrip("=")


def public_key(line: str) -> tuple[str, bytes]:
    """(type, blob) of an OpenSSH public key line; the type named in the line must be the type inside the blob."""
    parts = line.split()
    if len(parts) < 2:
        raise BadSignature(codes.KEY_MALFORMED, "not a public key line")
    try:
        blob = base64.b64decode(parts[1], validate=True)
        inner = _Reader(blob).string().decode("ascii")
    except (binascii.Error, UnicodeDecodeError) as exc:
        raise BadSignature(codes.KEY_MALFORMED, str(exc)) from exc
    if inner != parts[0]:
        raise BadSignature(codes.KEY_MALFORMED, "the key line names one type and holds another")
    return inner, blob


def parse(armored: str) -> Signature:
    """The fields of an armored SSH signature. Refuses anything it has no test for (0065): other key types, the
    WebAuthn signature layout, trailing bytes."""
    lines = [line.strip() for line in armored.strip().splitlines()]
    if len(armored) > MAX_SIGNATURE_BYTES or len(lines) < 3 or lines[0] != BEGIN or lines[-1] != END:
        raise BadSignature(codes.SIGNATURE_MALFORMED, "not an armored SSH signature")
    try:
        outer = _Reader(base64.b64decode("".join(lines[1:-1]), validate=True))
    except binascii.Error as exc:
        raise BadSignature(codes.SIGNATURE_MALFORMED, str(exc)) from exc
    if outer.take(len(MAGIC)) != MAGIC or outer.u32() != 1:
        raise BadSignature(codes.SIGNATURE_MALFORMED, "not version 1 of the SSH signature format")
    key_blob, namespace, reserved, hash_algorithm, sig_blob = (outer.string() for _ in range(5))
    if not outer.done or reserved:
        raise BadSignature(codes.SIGNATURE_MALFORMED, "bytes the format does not define")
    try:
        key_type = _Reader(key_blob).string().decode("ascii")
        inner = _Reader(sig_blob)
        signature_type = inner.string().decode("ascii")
        namespace_text, hash_text = namespace.decode("ascii"), hash_algorithm.decode("ascii")
    except UnicodeDecodeError as exc:
        raise BadSignature(codes.SIGNATURE_MALFORMED, str(exc)) from exc
    if key_type not in PRESENCE_KEY_TYPES:
        raise BadSignature(codes.KEY_TYPE_WITHOUT_PRESENCE, f"{key_type} signatures carry no presence flag")
    if signature_type != key_type:
        raise BadSignature(codes.SIGNATURE_TYPE_NOT_ACCEPTED, f"{signature_type} from a {key_type} key")
    if hash_text not in HASHES:
        raise BadSignature(codes.SIGNATURE_MALFORMED, f"hash {hash_text}")
    inner.string()  # the signature proper; ssh-keygen checks it
    flags = inner.take(1)[0]
    counter = inner.u32()
    if not inner.done:
        raise BadSignature(codes.SIGNATURE_MALFORMED, "bytes after the counter")
    return Signature(key_type, key_blob, namespace_text, hash_text, signature_type, flags, counter)


def ssh_keygen() -> str:
    return SYSTEM_SSH_KEYGEN if os.access(SYSTEM_SSH_KEYGEN, os.X_OK) else "ssh-keygen"


def check(armored: str, message: bytes, key_line: str, principal: str, *, user_verification: bool) -> Signature:
    """The parsed signature if it is a presence signature over `message` by exactly this key in the factory's
    namespace; BadSignature with the reason otherwise."""
    signature = parse(armored)
    wanted_type, wanted_blob = public_key(key_line)
    if wanted_type not in PRESENCE_KEY_TYPES:
        raise BadSignature(codes.KEY_TYPE_WITHOUT_PRESENCE, wanted_type)
    if signature.key_blob != wanted_blob:
        raise BadSignature(codes.KEY_NOT_THE_LISTED_KEY, "the signature was made by another key")
    if signature.namespace != NAMESPACE:
        raise BadSignature(codes.WRONG_NAMESPACE, signature.namespace)
    if not signature.user_present:
        raise BadSignature(codes.NO_USER_PRESENCE, f"flags 0x{signature.flags:02x}")
    if user_verification and not signature.user_verified:
        raise BadSignature(codes.NO_USER_VERIFICATION, f"flags 0x{signature.flags:02x}")
    with tempfile.TemporaryDirectory(prefix="factory-verify-") as tmp:
        signers, sig = Path(tmp) / "signers", Path(tmp) / "message.sig"
        signers.write_text(f'{principal} namespaces="{NAMESPACE}" {wanted_type} {base64.b64encode(wanted_blob).decode()}\n')
        sig.write_text(armored)
        env = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "LC_ALL": "C"}
        try:
            proc = subprocess.run([ssh_keygen(), "-Y", "verify", "-f", str(signers), "-I", principal, "-n", NAMESPACE,
                                   "-s", str(sig)], input=message, capture_output=True, env=env, timeout=VERIFY_TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise BadSignature(codes.VERIFIER_UNAVAILABLE, str(exc)) from exc
    if proc.returncode != 0:
        raise BadSignature(codes.SIGNATURE_DOES_NOT_VERIFY, proc.stderr.decode(errors="replace").strip()[:200])
    return signature
