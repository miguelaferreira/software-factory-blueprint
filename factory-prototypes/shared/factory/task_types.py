"""One list of task types (0165): the names of the intake design, and what each part of the factory calls them.

The gate store and the scheduler were built before the intake design named its types, and signed evidence carries their
names, so nothing is renamed. A type a part has no name for is refused here and not guessed.
"""

from __future__ import annotations

INTERFACE, TEST_WRITER, FEATURE, CHARACTERISATION, REFACTOR, DOCS, DEPENDENCY, PREPARE, TYPING = TASK_TYPES = (
    "interface", "test-writer", "feature", "characterisation", "refactor", "docs", "dependency", "prepare", "typing")
GATE_NAMES = {INTERFACE: "interface", TEST_WRITER: "test-writer", FEATURE: "feature", CHARACTERISATION: "characterisation",
              REFACTOR: "refactor", DOCS: "docs", DEPENDENCY: "dependency-update", TYPING: "typing"}
SCHEDULER_NAMES = {INTERFACE: "stub", TEST_WRITER: "test-writer", FEATURE: "feature", CHARACTERISATION: "characterisation",
                   REFACTOR: "refactor", DOCS: "docs"}


class UnknownTaskType(ValueError):
    """A task type this part of the factory has no name for."""


def _named(names: dict[str, str], task_type: str, part: str) -> str:
    if task_type not in names:
        raise UnknownTaskType(f"{part} knows no task type {task_type!r}")
    return names[task_type]


def for_gates(task_type: str) -> str:
    return _named(GATE_NAMES, task_type, "the gate store")


def for_scheduler(task_type: str) -> str:
    return _named(SCHEDULER_NAMES, task_type, "the scheduler")
