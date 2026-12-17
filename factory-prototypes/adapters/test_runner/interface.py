"""Test-runner contract for G2 and G3 (capability: run one ecosystem's protected tests so Z1 can judge them; 0046).

An adapter never runs anything. It tells Z1, from the text of the protected test files alone, which tests exist (the
manifest), where an expected value can be changed for a shadow run (0047), and which command the in-cell runner starts
for one test file. The command names the factory's harness, which writes one record per test to descriptor 3.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Protocol

ID_SEPARATOR = "::"  # a full test id is "<path>::<local id>"


@dataclass(frozen=True)
class FileManifest:
    """What one test file declares, read without running it.

    `ids` are the local test ids in source order, as the harness will report them. `bodies` maps each id to the SHA-256
    of the text of the test's own function. `shared` is the SHA-256 of the file's text with every test function body
    removed: a changed helper, import or fixture changes it. `problems` are reasons the manifest is not reliable
    ((code, message) pairs: a computed test name, two tests with one id, a file that does not parse); any problem fails
    G2 closed for the file."""

    path: str
    ids: tuple[str, ...]
    bodies: dict[str, str]
    shared: str
    problems: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Site:
    """One place where a test's expected value can be changed so that the test must then fail (0047).

    `start` and `end` are character offsets into the file's text of the span `perturb` replaces. `kind` is
    "string", "integer" or "truth" (an assertTrue/assertFalse or assert.ok swap)."""

    path: str
    test_id: str
    line: int
    start: int
    end: int
    kind: str


class TestRunner(Protocol):
    __test__ = False  # not a pytest class

    name: str
    ecosystem: str

    def is_test_file(self, path: str) -> bool:
        """Whether `path` is a file the framework would load tests from."""
        ...

    def manifest(self, path: str, text: str) -> FileManifest: ...

    def sites(self, path: str, text: str) -> list[Site]:
        """Perturbable sites: equality assertions with a literal, or truth assertions, that are top-level statements of
        a test body, with no return above them and no skip marker on the test."""
        ...

    def perturb(self, text: str, site: Site, rng: random.Random) -> str:
        """The file's text with the site's expected value changed to another plausible one. The result must differ from
        `text`, must still parse, and for "string" and "integer" must hold a value different from the original."""
        ...

    def synthetic(self, must_pass: bool, rng: random.Random) -> tuple[str, str, str]:
        """(file name, text, local test id) of a generated test for the fallback when a repository has no site."""
        ...

    def argv(self, path: str) -> list[str]:
        """The command the in-cell runner starts for one test file, in the repository root."""
        ...

    def env(self) -> dict[str, str]:
        """Environment variables the command needs (the dependency environment's paths)."""
        ...
