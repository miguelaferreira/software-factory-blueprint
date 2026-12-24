"""Gate policy, as the protected gate store holds it, and the path rules built on it.

Every path is compared in one normal form: Unicode compatibility-normalised, with
characters a file system ignores removed, trailing dots and spaces dropped and case
folded. The same form is used to match protected paths, to match the scope manifest and to
find two paths a case-insensitive file system would treat as one.
"""

from __future__ import annotations

import re
import sys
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
CLASS_IMPORT_SHADOWING = "import-shadowing"  # derived per repository (ShadowRules); no task type unlocks it (0034)
NEVER_UNLOCKED = frozenset({CLASS_AGENT_CONFIG, CLASS_IMPORT_SHADOWING})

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


def first_module(argv: tuple[str, ...]) -> str:
    """The module a test command starts with: `python3 -m unittest` starts with unittest, `pytest -q` with pytest,
    `./run_tests.py` with run_tests."""
    if "-m" in argv[:-1]:
        return argv[argv.index("-m") + 1].split(".")[0]
    return re.split(r"[.]", argv[0].rsplit("/", 1)[-1])[0]


@dataclass(frozen=True)
class ShadowRules:
    """Paths a candidate may not add because something there is imported in place of what the tests mean (0034, 0043).

    Python: a module or package at the top of an import root named like the standard library, a test framework, the
    test command's own first module or a dependency of the repository's own environment (0044): the command's working
    directory comes first on `sys.path`. Derived, not listed: the standard library's names come from the interpreter,
    the frameworks from the policy, the dependencies from the environment Z1 built for this repository.

    Node: any path with a `node_modules` segment (`segments`): a bare import takes the nearest one above the importing
    file. Top-level names are not looked up in Node, so `names` is empty for a TypeScript repository."""

    names: frozenset[str]
    roots: tuple[str, ...]
    suffixes: tuple[str, ...]
    segments: frozenset[str] = frozenset()

    @classmethod
    def derive(cls, policy_rules: dict, test_argv: tuple[str, ...], roots: tuple[str, ...] = ("",),
               installed: tuple[str, ...] = (), ecosystem: str = "python") -> "ShadowRules":
        rules = policy_rules.get(ecosystem, policy_rules)
        segments = frozenset(normal(s) for s in rules.get("segments", []))
        if not rules.get("top_level_names", True):
            return cls(frozenset(), (), (), segments)
        names = set(sys.stdlib_module_names) | set(rules["frameworks"]) | {first_module(test_argv)} | set(installed)
        return cls(frozenset(normal(n) for n in names), tuple(normal(r).strip("/") for r in roots),
                   tuple(rules["suffixes"]), segments)

    def shadows(self, path: str) -> bool:
        text = normal(path)
        if self.segments & set(text.split("/")):
            return True
        for root in self.roots:
            prefix = f"{root}/" if root else ""
            if not text.startswith(prefix):
                continue
            first, _, below = text[len(prefix):].partition("/")
            if below:  # a package, or a namespace package: any file below a directory with the name
                if first in self.names:
                    return True
            else:
                name, dot, suffix = first.partition(".")
                if name in self.names and dot and f".{suffix.rsplit('.', 1)[-1]}" in self.suffixes:
                    return True
        return False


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
        return set(types.get(task_type, {}).get("unlock", [])) - NEVER_UNLOCKED

    def tier_for(self, paths: list[str]) -> str:
        """The risk tier, from the paths a patch actually touches. Never from a claim."""
        tier = self.data["tiers"]["docs-only"]
        plain = all(path_problem(p.encode()) is None for p in paths)
        # A docs path is not enough: `docs/conf.py` is code that the documentation tools run. The extension too.
        docs = all(matches(p, tier["paths"]) and normal(PurePosixPath(p).suffix) in tier["extensions"] for p in paths)
        return "docs-only" if paths and plain and docs else "code"

    def gates_for(self, tier: str) -> list[str]:
        return list(self.data["tiers"][tier]["gates"])

    def tests_rule(self, task_type: str) -> str:
        """What a task type's new or changed tests must do on the base (0049): "red-first", "green-first" or ""."""
        return self.data["protected"]["task_types"].get(task_type, {}).get("tests", "")

    def structure_rule(self, task_type: str) -> str:
        """What a task type's source may look like, when that is judged in place of its mutants (0163), or ""."""
        return self.data["protected"]["task_types"].get(task_type, {}).get("structure", "")
