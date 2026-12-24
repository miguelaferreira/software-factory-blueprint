"""Refreshing the local name lists (Z1; 0140): the one job that asks a registry for everything it has."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

from adapters.registry.interface import RegistryFormat
from p12.names import NameList, write_names


def names_file(folder: Path, ecosystem: str) -> Path:
    return folder / ecosystem / "names.txt"


def refresh(form: RegistryFormat, get: Callable[[str], bytes], folder: Path, today: str) -> tuple[NameList, float]:
    """(the new list, seconds it took). The old list stays in place until the new one is complete."""
    started = time.monotonic()
    names, date = form.every_name(get)
    found = write_names(names, names_file(folder, form.ecosystem), date[:10] or today)
    return found, round(time.monotonic() - started, 1)


def load(folder: Path, ecosystems: list[str]) -> dict[str, NameList]:
    return {e: NameList(names_file(folder, e)) for e in ecosystems}
