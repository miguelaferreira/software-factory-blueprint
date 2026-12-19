"""A release tree, its identity and its gate-set version (0064 point 1, 0030, 0035). Pure functions over hashes.

A release tree holds `store/` (the gate store), `runner/` (every file the gate-set version hashes, by its path in the
factory repository), `extra/` (the rest of a factory release: the cell image's recipe and locks, the agent adapters, the
control plane), `host-tools.json` and `images.json`. The gate-set version is the formula of 0035, computed from the
tree, so a hook can compute it without the factory checkout.
"""

from __future__ import annotations

import hashlib

STORE, RUNNER, EXTRA = "store/", "runner/", "extra/"
HOST_TOOLS, IMAGES, REVOKES = "host-tools.json", "images.json", "revokes.json"
TOP_LEVEL = (HOST_TOOLS, IMAGES, REVOKES)


def tree_digest(hashes: dict[str, str]) -> str:
    """0030's digest over names and content hashes."""
    digest = hashlib.sha256()
    for name in sorted(hashes):
        digest.update(name.encode() + b"\0" + bytes.fromhex(hashes[name]))
    return digest.hexdigest()


def under(hashes: dict[str, str], prefix: str) -> dict[str, str]:
    return {name[len(prefix):]: value for name, value in hashes.items() if name.startswith(prefix)}


def release_id(hashes: dict[str, str]) -> str:
    return hashlib.sha256(b"factory-release-v1\0" + tree_digest(hashes).encode()).hexdigest()


def gate_set_version(hashes: dict[str, str], host_tools: bytes) -> str:
    """sha256 over the store's files, the runner's code and the host tools (0035), exactly as P14's store computes it."""
    digest = hashlib.sha256()
    digest.update(b"factory-gate-set-v2\0store\0" + tree_digest(under(hashes, STORE)).encode())
    digest.update(b"\0runner\0" + tree_digest(under(hashes, RUNNER)).encode())
    digest.update(b"\0host\0" + host_tools)
    return digest.hexdigest()


def extra_version(hashes: dict[str, str]) -> str:
    """One hash over a tree's `extra/` part: what the control plane compares before it starts an agent cell (0078).
    The gate-set version does not cover `extra/`, on purpose: no gate result depends on it."""
    return hashlib.sha256(b"factory-extra-v1\0" + tree_digest(under(hashes, EXTRA)).encode()).hexdigest()


def well_formed(paths: list[str]) -> str:
    """"" if every path belongs to a release tree, else the first that does not."""
    for path in paths:
        if not (path in TOP_LEVEL or path.startswith((STORE, RUNNER, EXTRA))) or ".." in path.split("/") or path.startswith("/"):
            return path
    return "" if HOST_TOOLS in paths else HOST_TOOLS
