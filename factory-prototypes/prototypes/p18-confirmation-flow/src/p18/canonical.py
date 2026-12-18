"""One byte encoding per value (0066 point 3).

UTF-8 JSON with sorted keys, no white space, ASCII only, no floats, one trailing newline. A stored file verifies only
if its bytes are exactly the canonical encoding of what it parses to, so a second encoding of the same request (key
order, white space, an escaped letter, a duplicate key) cannot verify alongside the first.
"""

from __future__ import annotations

import hashlib
import json

CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"  # no 0/O, 1/I/L, U: read aloud and compared across two screens
CODE_LENGTH = 8


class NotCanonical(ValueError):
    pass


def _check(value: object, where: str = "$") -> None:
    if isinstance(value, bool) or value is None or isinstance(value, (str, int)):
        return
    if isinstance(value, float):
        raise NotCanonical(f"{where}: floats have more than one spelling")
    if isinstance(value, list):
        for index, item in enumerate(value):
            _check(item, f"{where}[{index}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise NotCanonical(f"{where}: a key that is not a string")
            _check(item, f"{where}.{key}")
        return
    raise NotCanonical(f"{where}: {type(value).__name__} is not JSON")


def encode(value: object) -> bytes:
    _check(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii") + b"\n"


def _no_duplicates(pairs: list[tuple[str, object]]) -> dict:
    found: dict = {}
    for key, value in pairs:
        if key in found:
            raise NotCanonical(f"duplicate key {key!r}")
        found[key] = value
    return found


def _refuse(text: str) -> object:
    raise NotCanonical(f"{text}: not a number a request may hold")


def parse(data: bytes) -> object:
    """The value, if `data` is its canonical encoding; NotCanonical otherwise."""
    try:
        value = json.loads(data.decode("ascii"), object_pairs_hook=_no_duplicates, parse_float=_refuse, parse_constant=_refuse)
    except (UnicodeDecodeError, ValueError) as exc:
        raise NotCanonical(str(exc)) from exc
    if encode(value) != data:
        raise NotCanonical("the bytes are not the canonical encoding of what they parse to")
    return value


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest(value: object) -> str:
    return sha256(encode(value))


def short_code(hex_hash: str) -> str:
    """Eight characters an operator can compare between two displays (0066 point 5)."""
    number = int(hex_hash[:16], 16)
    out = []
    for _ in range(CODE_LENGTH):
        number, index = divmod(number, len(CODE_ALPHABET))
        out.append(CODE_ALPHABET[index])
    return "".join(out[:4]) + "-" + "".join(out[4:])
