"""Gate policy, as the protected gate store holds it, and the path rules built on it.

Every path is compared in one normal form: Unicode compatibility-normalised, with
characters a file system ignores removed, trailing dots and spaces dropped and case
folded. The same form is used to match protected paths, to match the scope manifest and to
find two paths a case-insensitive file system would treat as one.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import PurePosixPath

from factory.workspace_handoff import is_agent_config

# Characters HFS+ and APFS ignore in names, and bidirectional controls.
IGNORABLE = dict.fromkeys(map(ord, "‌‍‎‏‪‫‬‭‮⁠⁡⁢⁣"
                              "⁤⁪⁫⁬⁭⁮⁯﻿"))
SHORT_NAME = re.compile(r"~[0-9]")  # NTFS 8.3 aliases, e.g. TESTS~1 or GIT~1
CLASS_AGENT_CONFIG = "agent-config"  # 0013's list; no task type unlocks it
CLASS_GIT_DIR = "git-dir"

REASON_EMPTY_PATH = "empty-path"
REASON_ABSOLUTE = "absolute-path"
REASON_TRAVERSAL = "path-traversal"
REASON_GIT_DIR = "git-directory"
REASON_ODD_CHARACTERS = "odd-characters"
REASON_NOT_UTF8 = "path-not-utf8"


def normal(path: str) -> str:
    text = unicodedata.normalize("NFKC", path).translate(IGNORABLE)
    return "/".join(part.rstrip(". ") or part for part in text.split("/")).casefold()


def path_problem(raw: bytes) -> tuple[str, str] | None:
    """(reason, detail) when this path must never be in a candidate, whatever the policy."""
    try:
        path = raw.decode("utf-8")
    except UnicodeDecodeError:
        return REASON_NOT_UTF8, repr(raw)
    if not path:
        return REASON_EMPTY_PATH, path
    if path.startswith("/"):
        return REASON_ABSOLUTE, path
    if any(ord(c) < 32 or ord(c) == 127 for c in path) or "\\" in path or ":" in path:
        return REASON_ODD_CHARACTERS, repr(path)
    parts = normal(path).split("/")
    if any(p in ("", ".", "..") for p in parts):
        return REASON_TRAVERSAL, path
    if ".git" in parts or any(SHORT_NAME.search(p) for p in parts):
        return REASON_GIT_DIR, path
    return None


@lru_cache(maxsize=512)
def glob_regex(pattern: str) -> re.Pattern[str]:
    """`**/` is any number of directories, `**` anything, `*` and `?` stay inside one name."""
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def matches(path: str, patterns: list[str]) -> bool:
    candidate = normal(path)
    return any(glob_regex(normal(p)).match(candidate) for p in patterns)


@dataclass(frozen=True)
class Policy:
    data: dict = field(repr=False)

    @property
    def protected_classes(self) -> dict[str, list[str]]:
        return self.data["protected"]["classes"]

    def classes_of(self, path: str) -> set[str]:
        found = {name for name, patterns in self.protected_classes.items() if matches(path, patterns)}
        if is_agent_config(PurePosixPath(path)):
            found.add(CLASS_AGENT_CONFIG)
        return found

    def unlocked(self, task_type: str) -> set[str]:
        types = self.data["protected"]["task_types"]
        # An unknown task type unlocks nothing.
        return set(types.get(task_type, {}).get("unlock", [])) - {CLASS_AGENT_CONFIG}

    def tier_for(self, paths: list[str]) -> str:
        """The risk tier, from the paths a patch actually touches. Never from a claim."""
        docs = self.data["tiers"]["docs-only"]["paths"]
        plain = all(path_problem(p.encode()) is None for p in paths)
        return "docs-only" if paths and plain and all(matches(p, docs) for p in paths) else "code"

    def gates_for(self, tier: str) -> list[str]:
        return list(self.data["tiers"][tier]["gates"])
