"""Mutation contract for G3 (capability: diff-scoped mutants of one ecosystem's source; 0050).

An adapter turns the text of a source file and a set of changed lines into mutants, each a complete new text of the
file. It never runs anything: the in-cell runner swaps a mutant in and runs the protected tests.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Mutant:
    path: str
    line: int  # 1-based line of the change
    column: int  # 0-based column of the change
    operator: str  # e.g. "comparison", "arithmetic", "boolean", "constant", "return", "noop-comment", "noop-statement"
    original: str  # the replaced text
    mutated: str  # what replaced it
    text: str  # the whole file after the change


class Mutator(Protocol):
    name: str
    ecosystem: str

    def is_source(self, path: str) -> bool:
        """Whether `path` is non-test source of this ecosystem that can be mutated."""
        ...

    def mutants(self, path: str, text: str, lines: set[int]) -> list[Mutant]:
        """Every mutant whose change starts on one of `lines` (1-based), in source order. Deterministic. The one
        exception is `return-default` (0055): it belongs to a function with a line in `lines` and is placed at that
        function's first statement, wherever that is."""
        ...

    def noops(self, path: str, text: str) -> list[Mutant]:
        """The no-op controls: a comment line appended, and an empty statement appended. Behaviour must not change."""
        ...

    def executable_lines(self, path: str, text: str) -> set[int]:
        """Lines that hold a statement (for the advisory changed-line coverage)."""
        ...

    def check_argv(self, path: str) -> list[str] | None:
        """A command that exits 0 in the cell iff the file at `path` parses, or None when `mutants` already guarantees it."""
        ...
