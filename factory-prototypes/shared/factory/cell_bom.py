"""The cell image's bill of materials (B5): what the image is built from.

The Containerfile pins the base image by digest and the Debian snapshot apt
installs from; cell/lock/ holds the exact apt and npm versions. The build
fails if what it installed differs from apt.lock, and npm ci installs exactly
what the package-lock files say, so these files describe the image. Each run
manifest records them (`bom`), and the image carries a copy in /factory/lock/.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from adapters.sandbox.interface import SOURCE_DATE_EPOCH

ROOT = Path(__file__).resolve().parents[2]
CONTAINERFILE = ROOT / "shared" / "cell" / "Containerfile"
LOCK_DIR = ROOT / "shared" / "cell" / "lock"
APT_LOCK = LOCK_DIR / "apt.lock"
NPM_LOCKS = {"agents": LOCK_DIR / "agents" / "package-lock.json",
             "opencode-config": LOCK_DIR / "opencode-config" / "package-lock.json"}
ARG_BASE_IMAGE = "BASE_IMAGE"
ARG_DEBIAN_SNAPSHOT = "DEBIAN_SNAPSHOT"
NODE_MODULES = "node_modules/"


def containerfile_arg(name: str, text: str | None = None) -> str:
    text = CONTAINERFILE.read_text() if text is None else text
    match = re.search(rf"^ARG {name}=(\S+)$", text, re.MULTILINE)
    if not match:
        raise ValueError(f"Containerfile has no default for ARG {name}")
    return match.group(1)


def apt_packages(path: Path = APT_LOCK) -> dict[str, str]:
    packages = {}
    for line in path.read_text().splitlines():
        if line.strip():
            name, _, version = line.partition("=")
            packages[name] = version
    return packages


def npm_packages(path: Path) -> dict[str, str]:
    """Every package the lock file names, by its node_modules path, with its version.
    Platform packages for other systems are listed too; npm ci skips them."""
    lock = json.loads(path.read_text())
    return {key.removeprefix(NODE_MODULES): entry["version"]
            for key, entry in lock["packages"].items() if key and "version" in entry}


def source_date_epoch() -> int:
    """The image's one timestamp: the Debian snapshot it installs from."""
    snapshot = containerfile_arg(ARG_DEBIAN_SNAPSHOT)
    return int(datetime.strptime(snapshot, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp())


def build_args() -> dict[str, str]:
    return {SOURCE_DATE_EPOCH: str(source_date_epoch())}


def files_sha256() -> str:
    digest = hashlib.sha256()
    for path in [CONTAINERFILE, APT_LOCK, *NPM_LOCKS.values()]:
        digest.update(path.relative_to(ROOT).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def bom() -> dict:
    return {
        "base_image": containerfile_arg(ARG_BASE_IMAGE),
        "debian_snapshot": containerfile_arg(ARG_DEBIAN_SNAPSHOT),
        "apt": apt_packages(),
        "npm": {name: npm_packages(path) for name, path in NPM_LOCKS.items()},
        "sha256": files_sha256(),
    }
