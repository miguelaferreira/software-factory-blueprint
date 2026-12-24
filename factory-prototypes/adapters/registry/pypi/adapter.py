"""PyPI's documents: the project's JSON document in, the index's JSON page out (0138).

Only wheels that install on the cell's platform are served. A source archive runs its project's code when it is built,
so it never appears, whatever the rules say about its name.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import tomllib
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

from adapters.registry import versions
from adapters.registry.interface import (
    ASK_ARCHIVE,
    ASK_ARCHIVE_METADATA,
    ASK_METADATA,
    Archive,
    ArchiveFacts,
    Ask,
    PackageFacts,
    Release,
    Unreadable,
    Usage,
)

ECOSYSTEM = "pypi"
HOST, FILES_HOST = "pypi.org", "files.pythonhosted.org"
CONTENT_TYPE = "application/vnd.pypi.simple.v1+json"
SIMPLE, FILES = "simple/", "files/"  # below the mirror's prefix
METADATA_SUFFIX = ".metadata"
NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?")
MAX_NAME = 200
FILENAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+!-]*\.whl")
SHA256 = re.compile(r"[0-9a-f]{64}")
REQUIRES_PYTHON = re.compile(r"[0-9A-Za-z.*,<>=!~ ]{1,80}")
PRERELEASE = re.compile(r"\d(?:a|b|rc|\.dev|dev)\d*", re.IGNORECASE)
REPOSITORY = re.compile(r"https://(?:github\.com|gitlab\.com|codeberg\.org|bitbucket\.org)/[A-Za-z0-9._/-]{1,120}")
REPOSITORY_LABELS = ("repository", "source", "source code", "code", "github", "homepage")  # the labels publishers use for it, best first
NOT_THE_REPOSITORY = re.compile(r"/(?:-/)?(?:issues|pulls|releases|wiki|discussions|blob|tree)(?:/.*)?$|\.git$")
ACCOUNT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,60}")
MANIFEST_NAME = re.compile(r"^\s*name\s*=\s*[\"']?([A-Za-z0-9][A-Za-z0-9._-]*)", re.MULTILINE)
MAX_METADATA = 2 * 1024 * 1024
INDEX_LINK = re.compile(rb'<a href="/simple/([a-z0-9-]+)/">')


@dataclass(frozen=True)
class Platform:
    """The cell image's interpreter and machine: what decides whether a wheel is `built` for it."""
    minor: int = 11
    machine: str = "aarch64"

    def takes(self, filename: str) -> bool:
        parts = filename.removesuffix(".whl").split("-")
        if not filename.endswith(".whl") or len(parts) not in (5, 6):
            return False
        pythons, abis, platforms = (p.split(".") for p in parts[-3:])
        if not any(p == "any" or (p.endswith(f"_{self.machine}") and p.startswith(("manylinux", "linux"))) for p in platforms):
            return False
        exact = {f"cp3{self.minor}", f"py3{self.minor}", "py3", *(f"py3{m}" for m in range(self.minor))}
        if any(p in exact for p in pythons) and any(a in ("none", "abi3", f"cp3{self.minor}") for a in abis):
            return True
        older = {f"cp3{m}" for m in range(2, self.minor + 1)}
        return "abi3" in abis and any(p in older for p in pythons)


def _label_rank(label: str) -> int:
    return REPOSITORY_LABELS.index(label.lower()) if label.lower() in REPOSITORY_LABELS else len(REPOSITORY_LABELS)


def _object(document: bytes) -> dict:
    try:
        found = json.loads(document)
    except (ValueError, RecursionError) as error:
        raise Unreadable("not JSON") from error
    if not isinstance(found, dict):
        raise Unreadable("not an object")
    return found


class PypiRegistry:
    ecosystem = ECOSYSTEM
    hosts = frozenset({HOST, FILES_HOST})

    def __init__(self, platform: Platform = Platform()):
        self.platform = platform

    def normalise(self, name: str) -> str:
        return re.sub(r"[-_.]+", "-", name).lower()

    def name_ok(self, name: str) -> bool:
        return len(name) <= MAX_NAME and NAME.fullmatch(name) is not None

    def parse_path(self, path: str) -> Ask | None:
        path = unquote(path).lstrip("/")
        if path.startswith(SIMPLE):
            name = self.normalise(path[len(SIMPLE):].rstrip("/"))
            return Ask(ASK_METADATA, name) if self.name_ok(name) else None
        name, _, filename = path[len(FILES):].partition("/")
        if not path.startswith(FILES) or not self.name_ok(name):
            return None
        kind = ASK_ARCHIVE_METADATA if filename.endswith(METADATA_SUFFIX) else ASK_ARCHIVE
        filename = filename.removesuffix(METADATA_SUFFIX)
        return Ask(kind, name, filename) if FILENAME.fullmatch(filename) else None

    def metadata_url(self, name: str) -> str:
        return f"https://{HOST}/pypi/{name}/json"

    def _rows(self, doc: dict) -> dict[str, list[dict]]:
        found = doc.get("releases")
        if not isinstance(found, dict):
            raise Unreadable("no releases")
        return {v: [r for r in rows if isinstance(r, dict)] for v, rows in found.items() if isinstance(rows, list)}

    def every_name(self, get: Callable[[str], bytes]) -> tuple[Iterable[str], str]:
        found = [m.decode() for m in INDEX_LINK.findall(get(f"https://{HOST}/simple/"))]
        if not found:
            raise Unreadable("the index lists no project")
        return (n for n in found if self.name_ok(n)), ""  # the index has no date of its own: it is current

    def facts(self, name: str, document: bytes) -> PackageFacts:
        doc, releases = _object(document), {}
        info = doc.get("info")
        if not isinstance(info, dict) or self.normalise(str(info.get("name"))) != name:
            raise Unreadable("the document is about another name")
        for version, rows in self._rows(doc).items():
            archives, stamps = [], []
            for row in rows:
                filename, url = str(row.get("filename")), str(row.get("url"))
                if urlsplit(url).hostname != FILES_HOST or not url.startswith("https://"):
                    continue
                digests = row.get("digests")
                digest = str(digests.get("sha256")) if isinstance(digests, dict) else ""
                archives.append(Archive(filename, url, f"sha256:{digest}" if SHA256.fullmatch(digest) else "",
                                        FILENAME.fullmatch(filename) is not None and self.platform.takes(filename)))
                stamps.append(str(row.get("upload_time_iso_8601") or ""))
            if rows:  # a version with no files was never installable
                releases[version] = Release(version, max(stamps, default=""), tuple(archives), removed=all(r.get("yanked") for r in rows),
                                            prerelease=PRERELEASE.search(version) is not None)
        latest = info.get("version")
        links = info.get("project_urls")
        rows = sorted(links.items(), key=lambda row: _label_rank(str(row[0]))) if isinstance(links, dict) else []
        found = [REPOSITORY.match(str(address)) for _, address in rows]
        return PackageFacts(ECOSYSTEM, name, releases, latest if latest in releases else "", next((NOT_THE_REPOSITORY.sub("", m[0]) for m in found if m), ""))

    manifests = ("pyproject.toml", "setup.cfg", "setup.py")

    def publishers(self, document: bytes) -> tuple[str, ...]:
        ownership = _object(document).get("ownership")
        rows = ownership.get("roles") if isinstance(ownership, dict) else []
        names = [r.get("user") for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
        return tuple(dict.fromkeys(n for n in names if isinstance(n, str) and ACCOUNT.fullmatch(n)))

    def deprecated(self, document: bytes) -> bool:
        info = _object(document).get("info")
        marks = info.get("classifiers") if isinstance(info, dict) else []
        return "Development Status :: 7 - Inactive" in marks if isinstance(marks, list) else False

    def folder(self, document: bytes) -> str:
        return ""  # the index has no field for it

    def search_url(self, name: str) -> str:
        return ""

    def published_by_url(self, account: str) -> str:
        return ""

    def usages(self, document: bytes) -> tuple[Usage, ...]:
        return ()

    def stated_name(self, path: str, text: str) -> str:
        if path.endswith(".toml"):
            try:
                doc = tomllib.loads(text)
            except (tomllib.TOMLDecodeError, RecursionError):
                return ""
            tables = [doc.get("project"), (doc.get("tool") or {}).get("poetry") if isinstance(doc.get("tool"), dict) else {}]
            name = next((t["name"] for t in tables if isinstance(t, dict) and isinstance(t.get("name"), str)), "")
        else:
            match = MANIFEST_NAME.search(text)
            name = match[1] if match else ""
        name = self.normalise(name) if name else ""
        return name if self.name_ok(name) else ""

    def serve(self, document: bytes, facts: PackageFacts, admitted: frozenset[str]) -> tuple[bytes, str]:
        files = []
        for version, rows in self._rows(_object(document)).items():
            if version not in admitted or version not in facts.releases:
                continue
            built = {a.filename: a for a in facts.releases[version].built}
            for row in rows:
                archive = built.get(str(row.get("filename")))
                if archive is None:
                    continue
                entry = {"filename": archive.filename, "url": f"../../{FILES}{facts.name}/{archive.filename}",
                         "hashes": {"sha256": archive.hash.removeprefix("sha256:")}, "core-metadata": True,
                         "upload-time": facts.releases[version].published, "yanked": bool(row.get("yanked"))}
                python = row.get("requires_python")
                if isinstance(python, str) and REQUIRES_PYTHON.fullmatch(python):
                    entry["requires-python"] = python
                if isinstance(row.get("size"), int):
                    entry["size"] = row["size"]
                files.append(entry)
        page = {"meta": {"api-version": "1.1"}, "name": facts.name, "files": files,
                "versions": sorted({v for v in admitted if v in facts.releases}, key=self.order)}
        return json.dumps(page).encode(), CONTENT_TYPE

    def archive_hash(self, data: bytes) -> str:
        return "sha256:" + hashlib.sha256(data).hexdigest()

    def archive_metadata(self, data: bytes) -> bytes:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as wheel:
                found = [i for i in wheel.infolist() if re.fullmatch(r"[^/]+\.dist-info/METADATA", i.filename)]
                if len(found) != 1 or found[0].file_size > MAX_METADATA:
                    raise Unreadable("not one metadata file")
                return wheel.read(found[0])
        except (zipfile.BadZipFile, OSError, EOFError, RuntimeError, NotImplementedError) as error:
            raise Unreadable("not a wheel") from error

    def archive_facts(self, data: bytes) -> ArchiveFacts:
        """A wheel has no install scripts: the installer copies files and runs nothing."""
        text = self.archive_metadata(data).decode("utf-8", "replace").partition("\n\n")[0]
        found = re.findall(r"^Requires-Dist:\s*([A-Za-z0-9][A-Za-z0-9._-]*)", text, re.MULTILINE)
        return ArchiveFacts(False, tuple(sorted({self.normalise(n) for n in found})))

    def order(self, version: str) -> tuple:
        return versions.order(version)

    def in_range(self, version: str, wanted: str) -> bool:
        return versions.in_range(version, wanted)

    def refusal(self, code: str, message: str) -> bytes:
        return f"{code}: {message}\n".encode()
