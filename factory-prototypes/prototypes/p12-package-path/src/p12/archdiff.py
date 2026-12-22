"""What changed between two archives of one package, counted and shown (Z1; 0141 points 2 and 3). Nothing is run or written."""

from __future__ import annotations

import difflib
import io
import json
import re
import tarfile
import zipfile
import zlib
from dataclasses import asdict, dataclass
from pathlib import PurePosixPath

MAX_FILES, MAX_UNPACKED = 20_000, 200 * 1024 * 1024
MINIFIED_LINE = 2_000  # characters in one line of a script (guess)
SCRIPT_SUFFIXES = (".js", ".cjs", ".mjs", ".ts", ".py")
INSTALL_SCRIPTS = ("preinstall", "install", "postinstall")
CONNECTS = re.compile(r"https?://|\bfetch\s*\(|XMLHttpRequest|WebSocket|sendBeacon|[\"'](?:node:)?(?:https?|net|dgram|dns|tls)[\"']|"
                      r"\burllib|\bhttp\.client|\brequests\.|\bsocket\b|\baiohttp|\bhttpx")
STARTS = re.compile(r"child_process|\bexec(?:Sync|File)?\s*\(|\bspawn(?:Sync)?\s*\(|\bsubprocess\b|os\.(?:system|popen|exec)|"
                    r"\beval\s*\(|new\s+Function\s*\(|__import__\s*\(")
REQUIRES = re.compile(r"^Requires-Dist:\s*([A-Za-z0-9._-]+)", re.MULTILINE)
COMMENT = re.compile(r"^\s*(?:#|//|\*|/\*)")
INFO_DIR = re.compile(r"^[^/]+\.dist-info/")


class NotComparable(ValueError):
    """An archive that is not one of the two forms, or is over a limit."""


def unpack(data: bytes) -> dict[str, bytes]:
    """path -> content of a gzipped tar or a zip, in memory. The tar's first folder and a wheel's versioned folder name
    are taken off, so the two versions line up."""
    found: dict[str, bytes] = {}
    size = 0

    def add(name: str, declared: int, read) -> None:
        nonlocal size
        size += declared
        if len(found) >= MAX_FILES or size > MAX_UNPACKED:
            raise NotComparable("over the limits")
        if ".." in PurePosixPath(name).parts or name.startswith("/"):
            raise NotComparable("a path that leaves the archive")
        found[name] = read()

    try:
        if data[:2] == b"\x1f\x8b":
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
                for member in tar:
                    if member.isfile():
                        add(member.name.partition("/")[2] or member.name, member.size, lambda m=member: tar.extractfile(m).read())
        else:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for info in archive.infolist():
                    if not info.is_dir():
                        add(INFO_DIR.sub("dist-info/", info.filename), info.file_size, lambda i=info: archive.read(i))
    except (tarfile.TarError, zipfile.BadZipFile, EOFError, OSError, zlib.error, RuntimeError, NotImplementedError) as error:
        raise NotComparable("not a readable archive") from error
    return found


def _text(data: bytes) -> str | None:
    if b"\0" in data:
        return None
    try:
        return data.decode()
    except UnicodeDecodeError:
        return None


def _manifest(files: dict[str, bytes]) -> dict:
    try:
        found = json.loads(files.get("package.json", b"{}"))
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def _scripts(files: dict[str, bytes]) -> set[tuple[str, str]]:
    scripts = _manifest(files).get("scripts")
    found = {(k, str(v)) for k, v in scripts.items() if k in INSTALL_SCRIPTS} if isinstance(scripts, dict) else set()
    return found | ({("build-file", "binding.gyp")} if "binding.gyp" in files else set())


def _dependencies(files: dict[str, bytes]) -> set[str]:
    listed = _manifest(files).get("dependencies")
    metadata = _text(files.get("dist-info/METADATA", b"")) or ""
    return (set(listed) if isinstance(listed, dict) else set()) | {n.lower().replace("_", "-") for n in REQUIRES.findall(metadata)}


@dataclass(frozen=True)
class Summary:
    """Counts and names from the archives' own file lists. Only counts leave Z1 for a record."""
    files_added: tuple[str, ...]
    files_removed: tuple[str, ...]
    files_changed: tuple[str, ...]
    scripts_added: tuple[str, ...]
    dependencies_added: tuple[str, ...]
    lines_that_connect: int
    lines_that_start: int
    minified_added: tuple[str, ...]
    binary_added: tuple[str, ...]  # new or changed
    characters: int

    def counts(self) -> dict[str, int]:
        return {k: v if isinstance(v, int) else len(v) for k, v in asdict(self).items()}


def compare(before: dict[str, bytes], after: dict[str, bytes]) -> tuple[Summary, str]:
    """(the summary, the difference as unified text for the reviewer)."""
    added, removed = sorted(after.keys() - before.keys()), sorted(before.keys() - after.keys())
    changed = sorted(p for p in after.keys() & before.keys() if after[p] != before[p])
    connects = starts = 0
    minified, binary, parts = [], [], []
    for path in sorted([*added, *changed]):
        new = _text(after[path])
        old = _text(before.get(path, b"")) or ""
        if new is None:
            binary.append(path)
            parts.append(f"Binary file {path} added or changed ({len(after[path])} bytes)\n")
            continue
        if path.endswith("RECORD"):  # a wheel's own list of hashes: it changes with every file
            continue
        lines = list(difflib.unified_diff(old.splitlines(), new.splitlines(), f"a/{path}", f"b/{path}", lineterm="", n=2))
        fresh = [line[1:] for line in lines if line.startswith("+") and not line.startswith("+++")]
        if path.endswith(SCRIPT_SUFFIXES):
            connects += sum(bool(CONNECTS.search(line)) for line in fresh if not COMMENT.match(line))
            starts += sum(bool(STARTS.search(line)) for line in fresh if not COMMENT.match(line))
            if any(len(line) > MINIFIED_LINE for line in fresh):
                minified.append(path)
        parts.append("\n".join(lines) + "\n")
    parts += [f"File {path} removed\n" for path in removed]
    text = "".join(parts)
    return Summary(tuple(added), tuple(removed), tuple(changed),
                   tuple(sorted(name for name, _ in _scripts(after) - _scripts(before))),
                   tuple(sorted(_dependencies(after) - _dependencies(before))), connects, starts, tuple(minified), tuple(binary),
                   len(text)), text
