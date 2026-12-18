"""Refusal codes of the environment adapters' lock validation (0044 point 2), and the keys of `test_env`.

They are G0 finding codes: callers and tests import them from here so that no code is spelled twice.
"""

from __future__ import annotations

import re

# Python (`requirements.lock`)
LOCK_LINE_NOT_PINNED = "lock-line-not-pinned"  # anything but `name==version --hash=...`: URL, path, option, include
LOCK_HASH_MISSING = "lock-hash-missing"
LOCK_HASH_FORMAT = "lock-hash-format"  # a --hash that is not sha256 with 64 lower-case hex digits
LOCK_DUPLICATE = "lock-duplicate-package"

# Both ecosystems
LOCK_NAME_NOT_ALLOWED = "lock-name-not-allowed"

# npm (`package-lock.json` and `package.json`)
LOCK_UNREADABLE = "lock-unreadable"  # not JSON, or JSON of another shape than a version 3 lock
LOCK_VERSION = "lock-version-unsupported"
LOCK_ENTRY_KIND = "lock-entry-kind"  # link, bundled, workspace, a key outside node_modules/, a manifest override
LOCK_ALIAS = "lock-alias"
LOCK_RESOLVED = "lock-resolved-not-registry"
LOCK_INTEGRITY = "lock-integrity-missing"
LOCK_INSTALL_SCRIPT = "lock-install-script"
MANIFEST_UNREADABLE = "manifest-unreadable"
LOCK_MANIFEST_MISMATCH = "lock-manifest-mismatch"

# `test_env` keys that are not plain environment variables: the caller appends this one's value to PATH, after the
# system's directories (0056).
PATH_PREFIX_KEY = "PATH_PREFIX"

# 0056 point 4: a wildcard in an allowlist is a whole npm scope, `@scope/*`, and nothing else.
ALLOWLIST_ENTRY_NOT_VALID = "allowlist-entry-not-valid"
WILDCARD = "*"
SCOPE_WILDCARD = re.compile(r"@[a-z0-9][a-z0-9._-]*/\*")


def allowlist_problems(entries: frozenset[str] | list[str]) -> list[str]:
    """The entries the gate store must refuse: any wildcard that is not exactly a whole scope."""
    return sorted(e for e in entries if WILDCARD in e and not SCOPE_WILDCARD.fullmatch(e.lower()))
