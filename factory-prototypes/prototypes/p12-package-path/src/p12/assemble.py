"""The agent cell's copy of an environment, which Z1 adds packages to while the cell runs (0142 points 2 and 3).

A path that is in the copy is never replaced: a cell that has looked at a directory may keep seeing the old one after a
swap. The gates never use the copy; they mount the environment built from the lock.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from adapters.environment.interface import ENV_MOUNT, EnvironmentBuilder
from adapters.sandbox.interface import Mount
from p15.envs import MODULES_FILE, Environment


def _copy(source: Path, target: Path) -> None:
    """Links are copied as links: they are the build cell's, and are followed only inside a cell."""
    if source.is_symlink():
        os.symlink(os.readlink(source), target)
    elif source.is_dir():
        shutil.copytree(source, target, symlinks=True)
    else:
        shutil.copy2(source, target, follow_symlinks=False)


def _shared(path: Path) -> bool:
    """A directory that holds several packages' files: a scope, the command links, a namespace without a module of its own."""
    return path.name.startswith("@") or path.name in (".bin", "bin") or not any(
        (path / own).exists() for own in ("package.json", "__init__.py", "METADATA"))


class LiveCopy:
    def __init__(self, folder: Path, builder: EnvironmentBuilder, environment: Environment):
        self.folder, self.builder = Path(folder), builder
        self.versions = dict(environment.packages)
        shutil.copytree(environment.root, self.folder, symlinks=True)
        for inside, _ in builder.mounts():
            (self.folder / inside).mkdir(parents=True, exist_ok=True)  # it has to be there when the cell starts
        for path in [self.folder, *(p for p in self.folder.rglob("*") if p.is_dir() and not p.is_symlink())]:
            path.chmod(0o755)

    def mounts(self) -> list[Mount]:
        return [Mount(str(self.folder.resolve()), ENV_MOUNT, read_only=True),
                *(Mount(str((self.folder / inside).resolve()), where, read_only=True) for inside, where in self.builder.mounts())]

    def grow(self, environment: Environment) -> tuple[str, ...]:
        """Adds what is new. Returns the packages whose version differs from the copy's: they change in the next cell."""
        self._add(environment.root, self.folder, environment.root)
        changed = tuple(sorted(n for n, v in environment.packages.items() if self.versions.get(n, v) != v))
        self.versions = environment.packages | self.versions
        return changed

    def _add(self, source: Path, target: Path, root: Path) -> None:
        """What is directly below `root` belongs to the ecosystem, not to a package: npm's has the project's own manifest."""
        for entry in sorted(source.iterdir()):
            there = target / entry.name
            if entry.name == MODULES_FILE:
                continue
            if not os.path.lexists(there):
                _copy(entry, there)
                if entry.is_dir() and not entry.is_symlink():
                    for path in [there, *(p for p in there.rglob("*") if p.is_dir() and not p.is_symlink())]:
                        path.chmod(0o755)
            elif entry.is_dir() and there.is_dir() and not entry.is_symlink() and not there.is_symlink() and (source == root or _shared(entry)):
                self._add(entry, there, root)
