"""Node environments from a version 3 `package-lock.json`, installed by `npm ci` without scripts. See 0044.

The validator binds every entry to the public registry's tarball for the name in its `node_modules/` key, so an allowed
name cannot carry another package's bytes, and it refuses every entry kind that is not a registry tarball. The lock and
the manifest are an agent's to write: every shape other than the expected one is a refusal, never an exception.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from adapters.environment.codes import (
    SCOPE_WILDCARD,
    LOCK_ALIAS,
    LOCK_ENTRY_KIND,
    LOCK_INSTALL_SCRIPT,
    LOCK_INTEGRITY,
    LOCK_MANIFEST_MISMATCH,
    LOCK_NAME_NOT_ALLOWED,
    LOCK_RESOLVED,
    LOCK_UNREADABLE,
    LOCK_VERSION,
    MANIFEST_UNREADABLE,
    PATH_PREFIX_KEY,
)
from adapters.environment.interface import BUILD_INPUT, BUILD_OUTPUT, LockEntry

LOCK_FILE = "package-lock.json"
MANIFEST_FILE = "package.json"
NPMRC_FILE = ".npmrc"
REGISTRY = "https://registry.npmjs.org/"
# The factory's own npmrc: the repository's never reaches the build cell (0044 point 3).
NPMRC = f"ignore-scripts=true\nregistry={REGISTRY}\naudit=false\nfund=false\nupdate-notifier=false\n".encode()
LOCKFILE_VERSION = 3
NODE_DIR = "node"  # inside the environment: npm's --prefix
MODULES = "node_modules"
MODULES_PREFIX = f"{MODULES}/"
MODULES_MOUNT = f"/{MODULES}"  # Node's upward lookup from /workspace finds it, for both module systems
ROOT_KEY = ""
DEPENDENCY_SECTIONS = ("dependencies", "devDependencies", "optionalDependencies")
MANIFEST_STRINGS = ("name", "version", "type")
MANIFEST_KEPT = (*MANIFEST_STRINGS, "private", *DEPENDENCY_SECTIONS)
MANIFEST_FORBIDDEN = ("overrides", "resolutions", "bundleDependencies", "bundledDependencies", "workspaces")
ENTRY_STRINGS = ("name", "version", "resolved", "integrity")
ENTRY_FLAGS = ("link", "inBundle", "hasInstallScript")
_NAME = r"(?:@[A-Za-z0-9][A-Za-z0-9._~-]*/)?[A-Za-z0-9][A-Za-z0-9._~-]*"
KEY = re.compile(rf"{MODULES_PREFIX}{_NAME}(?:/{MODULES_PREFIX}{_NAME})*")
VERSION = re.compile(r"[0-9A-Za-z.+-]+")
INTEGRITY = re.compile(r"sha512-[A-Za-z0-9+/]{86}==")
RESOLVE_DIR = f"{BUILD_OUTPUT}/resolve"
MAX_LOCK = 20 * 1024 * 1024
RANGE = re.compile(r"[\^~<>=0-9.*xX |-]+")  # a plain semver range: no git, file, URL or `npm:` alias spec


class _Shape(ValueError):
    """A document that is JSON of another shape than the one npm writes."""


def _refuse_constant(token: str) -> object:
    raise _Shape(f"{token} is not JSON")  # Python's parser takes NaN and Infinity, npm's does not


def _object(text: str, what: str) -> dict:
    try:
        doc = json.loads(text, parse_constant=_refuse_constant)
    except (ValueError, RecursionError) as e:
        raise _Shape(f"{what} is not JSON: {str(e)[:120]}") from e
    if not isinstance(doc, dict):
        raise _Shape(f"{what} is not a JSON object")
    return doc


def _dependencies(doc: dict, what: str) -> dict[str, str]:
    """The union of the three dependency sections; `peerDependencies` are not installed for the root."""
    union: dict[str, str] = {}
    for section in DEPENDENCY_SECTIONS:
        entries = doc.get(section, {})
        if not isinstance(entries, dict) or not all(isinstance(v, str) for v in entries.values()):
            raise _Shape(f"{what}: {section} is not an object of name to range")
        union.update(entries)
    return union


def _lock(lock_text: str) -> tuple[dict, dict[str, dict]]:
    """(the lock, its `packages`), or _Shape. Entry fields this adapter reads have their types checked here."""
    lock = _object(lock_text, LOCK_FILE)
    packages = lock.get("packages")
    if not isinstance(packages, dict):
        raise _Shape(f"{LOCK_FILE}: packages is not an object")
    for key, entry in packages.items():
        shown = repr(key[:120])
        if not isinstance(entry, dict):
            raise _Shape(f"{LOCK_FILE}: the entry {shown} is not an object")
        if any(not isinstance(entry.get(f, ""), str) for f in ENTRY_STRINGS):
            raise _Shape(f"{LOCK_FILE}: the entry {shown} has a field that is not a string")
        if any(not isinstance(entry.get(f, False), bool) for f in ENTRY_FLAGS):
            raise _Shape(f"{LOCK_FILE}: the entry {shown} has a flag that is not true or false")
    if ROOT_KEY not in packages:
        raise _Shape(f"{LOCK_FILE}: packages has no root entry")
    return lock, packages


def _manifest(manifest_text: str) -> dict:
    manifest = _object(manifest_text, MANIFEST_FILE)
    if any(not isinstance(manifest.get(k, ""), str) for k in MANIFEST_STRINGS):
        raise _Shape(f"{MANIFEST_FILE}: name, version and type must be strings")
    if not isinstance(manifest.get("private", False), bool):
        raise _Shape(f"{MANIFEST_FILE}: private must be true or false")
    _dependencies(manifest, MANIFEST_FILE)
    return manifest


def package_name(key: str) -> str:
    """The package a `node_modules/` key installs: the part after the last `node_modules/`, at any nesting depth."""
    return key.rpartition(MODULES_PREFIX)[2]


def registry_url(name: str, version: str) -> str:
    """The one tarball address the registry serves a name and version at; the file name drops the scope."""
    return f"{REGISTRY}{name}/-/{name.rpartition('/')[2]}-{version}.tgz"


def _allowed(name: str, allowlist: frozenset[str] | None) -> bool:
    if allowlist is None:
        return True
    name = name.lower()
    entries = [a.lower() for a in allowlist]
    # A whole scope matches names under it; any other entry, wildcard or not, matches itself only (0056)
    return any(name.startswith(a[:-1]) if SCOPE_WILDCARD.fullmatch(a) else name == a for a in entries)


def _entry_refusals(key: str, entry: dict, allowlist: frozenset[str] | None) -> list[tuple[str, str]]:
    shown = repr(key[:120])
    if not KEY.fullmatch(key):
        return [(LOCK_ENTRY_KIND, f"{shown} is not a package under {MODULES_PREFIX} (a workspace or a path)")]
    name = package_name(key)
    version = entry.get("version", "")
    refusals: list[tuple[str, str]] = []
    if entry.get("link", False):
        refusals.append((LOCK_ENTRY_KIND, f"{shown} is a link, not a registry tarball"))
    if entry.get("inBundle", False):
        refusals.append((LOCK_ENTRY_KIND, f"{shown} is bundled inside another package's tarball"))
    if entry.get("name", name) != name:
        refusals.append((LOCK_ALIAS, f"{shown} is an alias: it installs {entry['name'][:120]!r} under the name {name}"))
    if not VERSION.fullmatch(version):
        refusals.append((LOCK_ENTRY_KIND, f"{shown} has no plain version"))
    if entry.get("resolved", "") != registry_url(name, version):
        refusals.append((LOCK_RESOLVED, f"{shown} does not resolve to the registry's tarball of {name} {version[:40]}"))
    if not INTEGRITY.fullmatch(entry.get("integrity", "")):
        refusals.append((LOCK_INTEGRITY, f"{shown} has no sha512 integrity"))
    if entry.get("hasInstallScript", False):
        refusals.append((LOCK_INSTALL_SCRIPT, f"{shown} has an install script, which the build does not run"))
    if not _allowed(name, allowlist):
        refusals.append((LOCK_NAME_NOT_ALLOWED, f"{name} is not on the repository's dependency allowlist"))
    return refusals


class NodeNpm:
    name = "npm"
    registry = "npm"
    ecosystem = "typescript"
    lock_file = LOCK_FILE
    manifest_file = MANIFEST_FILE

    def validate(self, lock_text: str, manifest_text: str, allowlist: frozenset[str] | None) -> list[tuple[str, str]]:
        try:
            lock, packages = _lock(lock_text)
            locked = _dependencies(packages[ROOT_KEY], f"{LOCK_FILE} root entry")
        except _Shape as e:
            return [(LOCK_UNREADABLE, str(e))]
        refusals: list[tuple[str, str]] = []
        version = lock.get("lockfileVersion")
        if type(version) is not int or version != LOCKFILE_VERSION:
            refusals.append((LOCK_VERSION, f"lockfileVersion is {str(version)[:40]!r}, not {LOCKFILE_VERSION}"))
        for key, entry in packages.items():
            if key != ROOT_KEY:
                refusals.extend(_entry_refusals(key, entry, allowlist))
        try:
            manifest = _manifest(manifest_text)
        except _Shape as e:
            return [*refusals, (MANIFEST_UNREADABLE, str(e))]
        for key in MANIFEST_FORBIDDEN:
            if key in manifest:
                refusals.append((LOCK_ENTRY_KIND, f"{MANIFEST_FILE} has {key}, which changes what the lock installs"))
        declared = _dependencies(manifest, MANIFEST_FILE)
        for name, spec in declared.items():
            if not RANGE.fullmatch(spec):
                refusals.append((LOCK_MANIFEST_MISMATCH, f"{name[:120]!r} is not required by a plain version range"))
        if declared != locked:
            differing = sorted(n for n in declared.keys() | locked.keys() if declared.get(n) != locked.get(n))
            refusals.append((LOCK_MANIFEST_MISMATCH,
                             f"{MANIFEST_FILE} and the lock's root entry disagree on: {', '.join(differing)[:200]}"))
        return refusals

    def direct(self, lock_text: str, manifest_text: str) -> frozenset[str]:
        return frozenset(_dependencies(_manifest(manifest_text), MANIFEST_FILE))

    def packages(self, lock_text: str) -> dict[str, str]:
        try:
            _, packages = _lock(lock_text)
        except _Shape:
            return {}
        entries = [(k, e["version"]) for k, e in packages.items() if KEY.fullmatch(k) and e.get("version")]
        top_level = [item for item in entries if item[0].count(MODULES_PREFIX) == 1]
        pins: dict[str, str] = {}
        for key, version in [*top_level, *entries]:  # the top-level copy is the one a bare import resolves to
            pins.setdefault(package_name(key), version)
        return pins

    def entries(self, lock_text: str) -> list[LockEntry]:
        _, packages = _lock(lock_text)
        found = {(package_name(k), e.get("version", ""), e.get("integrity", "")) for k, e in packages.items() if k != ROOT_KEY}
        return [LockEntry(name, version, (digest,)) for name, version, digest in sorted(found)]

    def inputs(self, lock_text: str, manifest_text: str) -> dict[str, bytes]:
        """Raises ValueError for a manifest `validate` would call unreadable: there is nothing to build from it."""
        manifest = _manifest(manifest_text)
        reduced = {k: manifest[k] for k in MANIFEST_KEPT if k in manifest}
        return {LOCK_FILE: lock_text.encode(), MANIFEST_FILE: json.dumps(reduced, sort_keys=True, indent=1).encode(),
                NPMRC_FILE: NPMRC}

    def build_steps(self, mirror: str) -> list[list[str]]:
        # The lock names the public registry; npm puts the host of --registry in its place for every archive.
        # npm installs beside the manifest it reads, so the inputs are copied next to the node_modules they produce.
        # Scripts are off twice (flag and npmrc); --userconfig keeps any other npmrc in the cell out of the install.
        target = f"{BUILD_OUTPUT}/{NODE_DIR}"
        copied = " ".join(f"{BUILD_INPUT}/{f}" for f in (MANIFEST_FILE, LOCK_FILE, NPMRC_FILE))
        return [["sh", "-c", f"mkdir -p {target} && cp {copied} {target}/"],
                ["npm", "ci", "--ignore-scripts", "--registry", f"{mirror}/npm/", "--no-audit", "--no-fund", "--prefix", target,
                 "--userconfig", f"{BUILD_INPUT}/{NPMRC_FILE}", "--cache", f"{BUILD_OUTPUT}/.cache/npm"]]

    def range_ok(self, wanted: str) -> bool:
        return not wanted or (len(wanted) <= 80 and RANGE.fullmatch(wanted) is not None and any(c.isdigit() for c in wanted))

    @staticmethod
    def _with(manifest: dict, name: str, wanted: str) -> dict:
        """The manifest with one more direct package, in the section that has it already or in `dependencies`."""
        section = next((s for s in DEPENDENCY_SECTIONS if name in manifest.get(s, {})), DEPENDENCY_SECTIONS[0])
        return manifest | {section: dict(sorted((manifest.get(section, {}) | {name: wanted}).items()))}

    def resolve_inputs(self, lock_text: str, manifest_text: str, name: str, wanted: str) -> dict[str, bytes]:
        return self.inputs(lock_text, json.dumps(self._with(_manifest(manifest_text), name, wanted)))

    def resolve_steps(self, mirror: str) -> list[list[str]]:
        copied = " ".join(f"{BUILD_INPUT}/{f}" for f in (MANIFEST_FILE, LOCK_FILE, NPMRC_FILE))
        return [["sh", "-c", f"mkdir -p {RESOLVE_DIR} && cp {copied} {RESOLVE_DIR}/"],
                ["npm", "install", "--package-lock-only", "--ignore-scripts", "--registry", f"{mirror}/npm/", "--no-audit", "--no-fund",
                 "--prefix", RESOLVE_DIR, "--userconfig", f"{BUILD_INPUT}/{NPMRC_FILE}", "--cache", f"{BUILD_OUTPUT}/.cache/npm"]]

    def resolved(self, output: Path, lock_text: str, manifest_text: str, name: str, wanted: str) -> tuple[str, str]:
        path = output / Path(RESOLVE_DIR).name / LOCK_FILE
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_LOCK:
            raise _Shape("the resolver left no lock")
        return path.read_text(), json.dumps(self._with(_manifest(manifest_text), name, wanted), indent=2) + "\n"

    def mounts(self) -> list[tuple[str, str]]:
        return [(f"{NODE_DIR}/{MODULES}", MODULES_MOUNT)]

    def test_env(self, root: str) -> dict[str, str]:
        return {PATH_PREFIX_KEY: f"{root}/{NODE_DIR}/{MODULES}/.bin"}
