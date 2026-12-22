"""Python environments from a hash-pinned `requirements.lock`, installed by pip as wheels only. See docs/decisions/0044.

The validator accepts one line format and nothing else, so that what reaches pip in the build cell is a list of registry
names, versions and hashes. Lines are joined and comments stripped the way pip's own requirements parser does it: a
validator that read a continuation or a comment differently from pip would let a line through unseen.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from urllib.parse import urlsplit

from adapters.environment.codes import (
    LOCK_DUPLICATE,
    LOCK_HASH_FORMAT,
    LOCK_HASH_MISSING,
    LOCK_LINE_NOT_PINNED,
    LOCK_NAME_NOT_ALLOWED,
)
from adapters.environment.interface import BUILD_INPUT, BUILD_OUTPUT, LockEntry

LOCK_FILE = "requirements.lock"
SITE_DIR = "python"  # inside the environment: pip's --target, and what PYTHONPATH points at
HASH_OPTION = "--hash="
COMMENT_LINE = re.compile(r"\s*#")  # pip: a comment line never continues onto the next line, backslash or not
COMMENT = re.compile(r"(^|\s+)#.*$")  # pip's COMMENT_RE
PIN = re.compile(r"([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)==([A-Za-z0-9.!+_-]+)")
HASH = re.compile(r"--hash=sha256:[0-9a-f]{64}")
SEPARATORS = re.compile(r"[-_.]+")
BLANKS = re.compile(r"[ \t]+")  # any other white space stays inside a token and fails the token's pattern


def normalise(name: str) -> str:
    """PEP 503: `Py_YAML`, `py.yaml` and `py-yaml` are one project on the index."""
    return SEPARATORS.sub("-", name).lower()


def _logical_lines(text: str) -> Iterator[str]:
    pending: list[str] = []
    for raw in text.splitlines():
        comment = COMMENT_LINE.match(raw) is not None
        if raw.endswith("\\") and not comment:
            pending.append(raw.strip("\\"))
            continue
        pending.append(f" {raw}" if comment else raw)
        yield "".join(pending)
        pending = []
    if pending:
        yield "".join(pending)


def _requirements(text: str) -> Iterator[str]:
    for joined in _logical_lines(text):
        if line := COMMENT.sub("", joined).strip(" \t"):
            yield line


def _parse(line: str) -> tuple[str, str, list[tuple[str, str]]]:
    """(normalised name, version, format refusals); the name is "" when the line is not a pin at all."""
    shown = repr(line[:120])
    pin, *options = BLANKS.split(line)
    m = PIN.fullmatch(pin)
    if not m or any(not o.startswith(HASH_OPTION) for o in options):
        return "", "", [(LOCK_LINE_NOT_PINNED, f"not `name==version --hash=sha256:...` and nothing else: {shown}")]
    refusals: list[tuple[str, str]] = []
    if not options:
        refusals.append((LOCK_HASH_MISSING, f"no --hash, so nothing binds the name to a file: {shown}"))
    elif any(not HASH.fullmatch(o) for o in options):
        refusals.append((LOCK_HASH_FORMAT, f"a --hash that is not sha256 with 64 lower-case hex digits: {shown}"))
    return normalise(m[1]), m[2], refusals


class PythonPip:
    name = "pip"
    registry = "pypi"
    ecosystem = "python"
    lock_file = LOCK_FILE
    manifest_file = ""

    def validate(self, lock_text: str, manifest_text: str, allowlist: frozenset[str] | None) -> list[tuple[str, str]]:
        allowed = {normalise(a) for a in allowlist or ()}
        seen: set[str] = set()
        refusals: list[tuple[str, str]] = []
        for line in _requirements(lock_text):
            name, _, found = _parse(line)
            refusals.extend(found)
            if not name:
                continue
            if name in seen:
                refusals.append((LOCK_DUPLICATE, f"{name} is pinned more than once"))
            seen.add(name)
            if allowlist is not None and name not in allowed:
                refusals.append((LOCK_NAME_NOT_ALLOWED, f"{name} is not on the repository's dependency allowlist"))
        return refusals

    def packages(self, lock_text: str) -> dict[str, str]:
        pins: dict[str, str] = {}
        for line in _requirements(lock_text):
            name, version, found = _parse(line)
            if name and not found:
                pins.setdefault(name, version)
        return pins

    def entries(self, lock_text: str) -> list[LockEntry]:
        found = []
        for line in _requirements(lock_text):
            name, version, refused = _parse(line)
            if name and not refused:
                found.append(LockEntry(name, version, tuple(o.removeprefix(HASH_OPTION) for o in BLANKS.split(line)[1:])))
        return found

    def inputs(self, lock_text: str, manifest_text: str) -> dict[str, bytes]:
        return {LOCK_FILE: lock_text.encode()}

    def build_steps(self, mirror: str) -> list[list[str]]:
        # No resolution (--no-deps), no source build (--only-binary), no unpinned file (--require-hashes), no
        # configuration from the cell (--isolated), no .pyc files that would differ between two builds (--no-compile).
        return [["python3", "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "--no-cache-dir",
                 "--no-compile", "--no-deps", "--require-hashes", "--only-binary=:all:", "--isolated",
                 "--index-url", f"{mirror}/pypi/simple/", "--trusted-host", urlsplit(mirror).hostname or "",
                 "--target", f"{BUILD_OUTPUT}/{SITE_DIR}", "-r", f"{BUILD_INPUT}/{LOCK_FILE}"]]

    def mounts(self) -> list[tuple[str, str]]:
        return []

    def test_env(self, root: str) -> dict[str, str]:
        return {"PYTHONPATH": f"{root}/{SITE_DIR}"}
