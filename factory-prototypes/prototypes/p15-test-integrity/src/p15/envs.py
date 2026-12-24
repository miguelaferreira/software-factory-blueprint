"""Dependency environments (0044): one per (name, lock, gate image), built by Z1 in a build cell, kept read-only.

`resolve` gives the environment for a lock, from the cache or from a build. A cached environment is hashed again the
first time a process uses it; one that no longer matches its recorded digest is thrown away and rebuilt. The digest is
what gate results are bound to (0045).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, ContextManager, Protocol

from adapters.environment.interface import BUILD_INPUT, BUILD_OUTPUT, EnvironmentBuilder
from adapters.sandbox.interface import Mount, SandboxRuntime
from factory import events as ev
from p14 import gatecell

BUILDER_VERSION = "2"  # part of every key: bump when the build steps or the layout change
KEY_DOMAIN = b"factory-environment-key-v1\0"
DIGEST_DOMAIN = b"factory-environment-tree-v1\0"
COMBINED_DOMAIN = b"factory-environment-v1\0"
NO_ENVIRONMENT = "none"  # the fifth key when no environment could be resolved (0045)
RECORD_FILE = "env.json"
TREE_DIR = "tree"
MODULES_FILE = "installed-modules.json"
BUILD_TIMEOUT_S = 900
GATE = "environment"


class BuildFailed(RuntimeError):
    """The build cell did not produce the environment: a hash did not match, the registry refused, or it timed out."""


@dataclass(frozen=True)
class Route:
    """A build cell's way out (0144): the network it joins and the mirror's address on it."""
    network: str
    mirror: str


class Edge(Protocol):
    def open(self, name: str) -> ContextManager[Route]:
        """A network of its own for one build, with a route to the registry mirror and nothing else."""
        ...


@dataclass(frozen=True)
class Environment:
    name: str
    key: str
    digest: str
    root: Path  # the built tree, read-only
    size_bytes: int
    files: int
    packages: dict[str, str]
    modules: tuple[str, ...]
    build_s: float | None  # None when it came from the cache
    builder: str


def tree_digest(root: Path) -> tuple[str, int, int]:
    """(digest, bytes, files) over every path below `root`: its type, its executable bit and its content or link target."""
    digest, size, count = hashlib.sha256(DIGEST_DOMAIN), 0, 0
    for folder, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted([*files, *[d for d in dirs if os.path.islink(os.path.join(folder, d))]]):
            path = os.path.join(folder, name)
            relative = os.path.relpath(path, root).encode()
            info = os.lstat(path)
            if stat.S_ISLNK(info.st_mode):
                body, kind = os.readlink(path).encode(), b"l"
            else:
                with open(path, "rb") as handle:
                    body = hashlib.file_digest(handle, "sha256").digest()
                kind = b"x" if info.st_mode & 0o100 else b"f"
                size += info.st_size
            count += 1
            digest.update(len(relative).to_bytes(4, "big") + relative + kind + len(body).to_bytes(4, "big") + body)
    return digest.hexdigest(), size, count


def make_read_only(root: Path) -> None:
    for folder, dirs, files in os.walk(root):
        for name in files:
            path = os.path.join(folder, name)
            if not os.path.islink(path):
                os.chmod(path, 0o555 if os.stat(path).st_mode & 0o100 else 0o444)
        os.chmod(folder, 0o555)


def remove_tree(root: Path) -> None:
    for folder, _dirs, _files in os.walk(root):
        os.chmod(folder, 0o755)
    shutil.rmtree(root, ignore_errors=True)


def combined_key(*environments: Environment | None) -> str:
    """The fifth key of a result (0045): the digests of the repository's environment and of the tool environment."""
    if any(e is None for e in environments):
        return NO_ENVIRONMENT
    digest = hashlib.sha256(COMBINED_DOMAIN)
    for environment in environments:
        digest.update(environment.digest.encode() + b"\0")  # type: ignore[union-attr]
    return digest.hexdigest()


@dataclass
class Environments:
    runtime: SandboxRuntime | None
    image: str
    state_dir: Path
    log: Callable[..., None] = lambda kind, **data: None
    verified: set[str] = field(default_factory=set)
    stats: dict[str, int] = field(default_factory=lambda: {"hits": 0, "builds": 0, "mismatches": 0})
    builds: list[dict] = field(default_factory=list)
    _image_digest: str = ""
    edge: Edge | None = None  # without one nothing is built: there is no fall back to an open network (0144)

    def image_digest(self) -> str:
        if not self._image_digest:
            self._image_digest = self.runtime.image_digest(self.image) if self.runtime else "no-runtime"
        return self._image_digest

    def key(self, name: str, builder: EnvironmentBuilder, inputs: dict[str, bytes]) -> str:
        digest = hashlib.sha256(KEY_DOMAIN)
        parts = [name, builder.name, BUILDER_VERSION, self.image_digest(),
                 *[f"{k}:{hashlib.sha256(v).hexdigest()}" for k, v in sorted(inputs.items())]]
        digest.update(json.dumps(parts).encode())
        return digest.hexdigest()

    def cached(self, key: str) -> Environment | None:
        """The cached environment for `key`, if it is there and still what its record says."""
        home = self.state_dir / key
        record_file = home / RECORD_FILE
        if not record_file.is_file():
            return None
        record = json.loads(record_file.read_text())
        root = home / TREE_DIR
        if key not in self.verified:
            if tree_digest(root)[0] != record["digest"]:
                self.stats["mismatches"] += 1
                self.log(ev.KIND_ENVIRONMENT_CACHE_MISMATCH, name=record["name"], key=key, recorded=record["digest"])
                remove_tree(home)
                return None
            self.verified.add(key)
        return Environment(record["name"], key, record["digest"], root, record["size_bytes"], record["files"],
                           record["packages"], tuple(record["modules"]), None, record["builder"])

    def resolve(self, name: str, builder: EnvironmentBuilder, lock_text: str, manifest_text: str,
                build: bool = True) -> Environment | None:
        """The environment for an already validated lock. `build=False` never starts a cell (the merge function's
        side, 0045) and gives None when the environment is not there."""
        inputs = builder.inputs(lock_text, manifest_text)
        key = self.key(name, builder, inputs)
        found = self.cached(key)
        if found is not None:
            self.stats["hits"] += 1
            return found
        if not build:
            return None
        if self.runtime is None:
            raise BuildFailed("no sandbox runtime to build an environment with")
        if self.edge is None:
            raise BuildFailed(ev.CODE_NO_ROUTE_TO_A_MIRROR)
        with self.edge.open(name) as route:
            return self._build(name, key, builder, lock_text, inputs, route)

    def _build(self, name: str, key: str, builder: EnvironmentBuilder, lock_text: str, inputs: dict[str, bytes],
               route: Route) -> Environment:
        home = self.state_dir / key
        staging = self.state_dir / f"{key}.building-{os.getpid()}"
        remove_tree(staging)
        (staging / "in").mkdir(parents=True)
        (staging / TREE_DIR).mkdir()
        for file_name, data in inputs.items():
            (staging / "in" / file_name).write_bytes(data)
        packages = builder.packages(lock_text)
        job = {"build": True, "steps": builder.build_steps(route.mirror) if packages else [], "list_modules": builder.ecosystem == "python"}
        started = time.monotonic()
        run = gatecell.run_job(self.runtime, self.image, job, gate=GATE, network=route.network, timeout_s=BUILD_TIMEOUT_S,
                               mounts=[Mount(str(staging / "in"), BUILD_INPUT, read_only=True),
                                       Mount(str(staging / TREE_DIR), BUILD_OUTPUT, read_only=False)])
        build_s = round(time.monotonic() - started, 2)
        failed = [s for s in run.steps if s["exit_code"] != 0]
        if run.error or failed:
            reason = run.error or failed[0]["output"][-600:]
            remove_tree(staging)
            self.log(ev.KIND_ENVIRONMENT_REFUSED, name=name, key=key, stage="build", reason=reason[:300])
            raise BuildFailed(reason)
        root = staging / TREE_DIR
        modules = json.loads((root / MODULES_FILE).read_text()) if (root / MODULES_FILE).is_file() else []
        make_read_only(root)
        digest, size, count = tree_digest(root)
        record = {"name": name, "key": key, "digest": digest, "size_bytes": size, "files": count, "packages": packages,
                  "modules": modules, "builder": builder.name, "builder_version": BUILDER_VERSION, "image": self.image,
                  "image_digest": self.image_digest(), "build_s": build_s,
                  "inputs": {k: hashlib.sha256(v).hexdigest() for k, v in sorted(inputs.items())},
                  "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        (staging / RECORD_FILE).write_text(json.dumps(record, indent=1, sort_keys=True))
        remove_tree(staging / "in")
        remove_tree(home)
        staging.rename(home)
        self.verified.add(key)
        self.stats["builds"] += 1
        self.builds.append({k: record[k] for k in ("name", "key", "digest", "size_bytes", "files", "build_s", "builder")})
        self.log(ev.KIND_ENVIRONMENT_BUILT, name=name, key=key, digest=digest, size_bytes=size, build_s=build_s,
                 packages=len(packages))
        return Environment(name, key, digest, home / TREE_DIR, size, count, packages, tuple(modules), build_s, builder.name)


class MountRefused(RuntimeError):
    """A path an environment would be mounted from is a link, or not a directory (0056 point 2)."""


MOUNT_NOT_A_DIRECTORY = "environment-mount-not-a-directory"


def _real_directory(base: Path, relative: Path) -> Path:
    """`base / relative` when every component below `base` is a directory and none is a link. `base` is the
    environment store's own directory, resolved once: a link above it is the operator's, not the build cell's."""
    current = base
    for part in relative.parts:
        current = current / part
        info = os.lstat(current)  # never follows a link
        if not stat.S_ISDIR(info.st_mode):
            raise MountRefused(f"{MOUNT_NOT_A_DIRECTORY}: {relative.as_posix()} at {part}")
    return current


def mounts(environment: Environment, builder: EnvironmentBuilder, target: str) -> list[Mount]:
    """The read-only mounts that put an environment into a cell at `target`, plus the builder's extra ones. The bind
    mount's source is resolved on the host, so a link anywhere in the path is refused, not followed (0056)."""
    store = environment.root.parent.parent
    base = store.resolve()
    own = environment.root.relative_to(store)
    found = [Mount(str(_real_directory(base, own)), target, read_only=True)]
    for inside, where in builder.mounts():
        path = environment.root / inside
        if not os.path.lexists(path):
            continue  # the builder's optional extra: this environment has none
        found.append(Mount(str(_real_directory(base, own / inside)), where, read_only=True))
    return found
