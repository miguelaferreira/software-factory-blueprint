"""The npm registry's documents: the full packument in, an install document out (0138)."""

from __future__ import annotations

import base64
import gzip
import hashlib
import io
import json
import re
import tarfile
import zlib
from collections.abc import Callable, Iterable
from urllib.parse import quote, unquote

from adapters.registry import versions
from adapters.registry.interface import ASK_ARCHIVE, ASK_METADATA, Archive, ArchiveFacts, Ask, PackageFacts, Release, Unreadable, Usage

ECOSYSTEM = "npm"
HOST = "registry.npmjs.org"
CONTENT_TYPE = "application/json"
INSTALL_SCRIPTS = ("preinstall", "install", "postinstall")
IMPLICIT_BUILD = "binding.gyp"  # npm compiles a package that has one, with no script declared
NOT_VERSIONS = frozenset({"created", "modified", "unpublished"})
# What a package manager needs to resolve and install. Everything else in a version's manifest stays out.
KEPT_OBJECTS = ("dependencies", "optionalDependencies", "peerDependencies", "peerDependenciesMeta", "engines", "bin", "directories")
KEPT_LISTS = ("os", "cpu", "libc", "bundleDependencies", "bundledDependencies")
KEPT_DIST = ("integrity", "shasum", "unpackedSize", "fileCount")
DEPRECATED = "deprecated by its publisher"  # npm prefers versions without the mark; the publisher's text isn't passed on
NAME = re.compile(r"(?:@[a-z0-9~-][a-z0-9._~-]*/)?[A-Za-z0-9~_-][A-Za-z0-9._~-]*")
MAX_NAME = 214
VERSION = re.compile(r"\d+\.\d+\.\d+[0-9A-Za-z.+-]*")
INTEGRITY = re.compile(r"sha512-[A-Za-z0-9+/]{86}==")
REPOSITORY = re.compile(r"(?:git\+)?(?:https|git|ssh)://(?:git@)?([a-z0-9.-]+/[A-Za-z0-9._/-]{1,120})")
FOLDER = re.compile(r"[A-Za-z0-9_@-][A-Za-z0-9._@-]*(?:/[A-Za-z0-9_@-][A-Za-z0-9._@-]*){0,7}")
ACCOUNT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,60}")
MAX_MEMBERS, MAX_MANIFEST = 50_000, 2 * 1024 * 1024
MAX_UNPACKED = 512 * 1024 * 1024
# The registry's own bulk listing is on another host. This package holds the same list, is republished every day by a
# third party, and is read as data: nothing in it is installed or run.
NAMES_PACKAGE, NAMES_MEMBER = "all-the-package-names", "package/names.json"


def _object(document: bytes) -> dict:
    try:
        found = json.loads(document)
    except (ValueError, RecursionError) as error:
        raise Unreadable("not JSON") from error
    if not isinstance(found, dict):
        raise Unreadable("not an object")
    return found


def _sub(document: dict, key: str) -> dict:
    found = document.get(key)
    return found if isinstance(found, dict) else {}


def _count(value: object) -> int:
    """The registry writes some counts as text."""
    return int(value) if isinstance(value, (int, str)) and str(value).isdecimal() else 0


def _runs_scripts(manifest: dict) -> bool:
    scripts = _sub(manifest, "scripts")
    return any(scripts.get(name) for name in INSTALL_SCRIPTS) or bool(manifest.get("gypfile")) or bool(manifest.get("hasInstallScript"))


def archive_name(name: str, version: str) -> str:
    return f"{name.rpartition('/')[2]}-{version}.tgz"


class NpmRegistry:
    ecosystem = ECOSYSTEM
    hosts = frozenset({HOST})

    def normalise(self, name: str) -> str:
        return name

    def name_ok(self, name: str) -> bool:
        return len(name) <= MAX_NAME and NAME.fullmatch(name) is not None

    def parse_path(self, path: str) -> Ask | None:
        name, mark, filename = unquote(path).strip("/").partition("/-/")
        if not self.name_ok(name) or (mark and (not filename.endswith(".tgz") or "/" in filename)):
            return None
        return Ask(ASK_ARCHIVE if mark else ASK_METADATA, name, filename)

    def metadata_url(self, name: str) -> str:
        return f"https://{HOST}/{quote(name, safe='@')}"

    def archive_url(self, name: str, version: str) -> str:
        return f"https://{HOST}/{name}/-/{archive_name(name, version)}"

    def every_name(self, get: Callable[[str], bytes]) -> tuple[Iterable[str], str]:
        facts = self.facts(NAMES_PACKAGE, get(self.metadata_url(NAMES_PACKAGE)))
        if not facts.latest:
            raise Unreadable("the name list has no latest release")
        archive = facts.releases[facts.latest].archives[0]
        data = get(archive.url)
        if self.archive_hash(data) != archive.hash:
            raise Unreadable("the name list's archive does not have the hash the registry gives")
        try:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
                member = tar.getmember(NAMES_MEMBER)
                if not member.isfile() or member.size > MAX_UNPACKED:
                    raise Unreadable("the name list is not a file of a usable size")
                names = json.loads(tar.extractfile(member).read())  # type: ignore[union-attr]
        except (KeyError, ValueError, tarfile.TarError, EOFError, OSError, zlib.error) as error:
            raise Unreadable("the name list is not readable") from error
        if not isinstance(names, list):
            raise Unreadable("the name list is not a list")
        return (n for n in names if isinstance(n, str) and self.name_ok(n)), facts.releases[facts.latest].published

    def facts(self, name: str, document: bytes) -> PackageFacts:
        doc = _object(document)
        if doc.get("name") != name:
            raise Unreadable("the document is about another name")
        times, releases = _sub(doc, "time"), {}
        for version, manifest in _sub(doc, "versions").items():
            if not VERSION.fullmatch(version) or not isinstance(manifest, dict):
                continue
            integrity = _sub(manifest, "dist").get("integrity")
            integrity = integrity if isinstance(integrity, str) and INTEGRITY.fullmatch(integrity) else ""
            published = times.get(version)
            releases[version] = Release(
                version, published if isinstance(published, str) else "",
                (Archive(archive_name(name, version), self.archive_url(name, version), integrity, True),),
                install_script=_runs_scripts(manifest), prerelease="-" in version.partition("+")[0])
        latest = _sub(doc, "dist-tags").get("latest")
        repository = doc.get("repository")
        address = repository.get("url") if isinstance(repository, dict) else repository
        link = REPOSITORY.match(address) if isinstance(address, str) else None
        return PackageFacts(ECOSYSTEM, name, releases, latest if latest in releases else "", f"https://{link[1].removesuffix('.git')}" if link else "")

    manifests = ("package.json",)

    def publishers(self, document: bytes) -> tuple[str, ...]:
        rows = _object(document).get("maintainers")
        names = [r.get("name") for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
        return tuple(n for n in names if isinstance(n, str) and ACCOUNT.fullmatch(n))

    def deprecated(self, document: bytes) -> bool:
        doc = _object(document)
        return bool(_sub(_sub(doc, "versions"), str(_sub(doc, "dist-tags").get("latest"))).get("deprecated"))

    def folder(self, document: bytes) -> str:
        found = _sub(_object(document), "repository").get("directory")
        found = found.strip("/").removeprefix("./") if isinstance(found, str) else ""
        return found if FOLDER.fullmatch(found) else ""

    def search_url(self, name: str) -> str:
        return f"https://{HOST}/-/v1/search?text={quote(name, safe='')}&size=20"

    def published_by_url(self, account: str) -> str:
        return f"https://{HOST}/-/v1/search?text=maintainer:{quote(account, safe='')}&size=20&popularity=1.0&quality=0.0&maintenance=0.0"

    def usages(self, document: bytes) -> tuple[Usage, ...]:
        rows, found = _object(document).get("objects"), []
        for row in rows if isinstance(rows, list) else []:
            name = _sub(row, "package").get("name") if isinstance(row, dict) else ""
            if isinstance(name, str) and self.name_ok(name):
                found.append(Usage(name, _count(_sub(row, "downloads").get("monthly")), _count(row.get("dependents"))))
        return tuple(found)

    def stated_name(self, path: str, text: str) -> str:
        try:
            found = json.loads(text)
        except (ValueError, RecursionError):
            return ""
        name = found.get("name") if isinstance(found, dict) else ""
        return name if isinstance(name, str) and self.name_ok(name) else ""

    def dates(self, name: str, document: bytes) -> tuple[dict[str, str], list[str]]:
        """(publish time of every version the registry remembers, removed ones included; the versions it still lists)."""
        doc = _object(document)
        if doc.get("name") != name:
            raise Unreadable("the document is about another name")
        times = {v: t for v, t in _sub(doc, "time").items() if v not in NOT_VERSIONS and VERSION.fullmatch(v) and isinstance(t, str)}
        return times, sorted(v for v in _sub(doc, "versions") if VERSION.fullmatch(v))

    def serve(self, document: bytes, facts: PackageFacts, admitted: frozenset[str]) -> tuple[bytes, str]:
        doc = _object(document)
        out = {}
        for version, manifest in _sub(doc, "versions").items():
            if version not in admitted or version not in facts.releases:
                continue
            release = facts.releases[version]
            dist = {k: v for k, v in _sub(manifest, "dist").items() if k in KEPT_DIST}
            entry = {"name": facts.name, "version": version, "dist": dist | {"tarball": release.archives[0].url}}
            entry |= {k: manifest[k] for k in KEPT_OBJECTS if isinstance(manifest.get(k), dict)}
            entry |= {k: manifest[k] for k in KEPT_LISTS if isinstance(manifest.get(k), (list, bool))}
            if isinstance(manifest.get("bin"), str):
                entry["bin"] = manifest["bin"]
            if manifest.get("deprecated"):
                entry["deprecated"] = DEPRECATED
            if release.install_script:
                entry["hasInstallScript"] = True
            out[version] = entry
        tags = {k: v for k, v in _sub(doc, "dist-tags").items() if v in out}
        if out and "latest" not in tags:
            final = [v for v in out if not facts.releases[v].prerelease] or list(out)
            tags["latest"] = max(final, key=self.order)
        times = {v: facts.releases[v].published for v in out}
        stamps = sorted(t for t in times.values() if t)
        if stamps:
            times |= {"created": stamps[0], "modified": stamps[-1]}
        return json.dumps({"name": facts.name, "dist-tags": tags, "versions": out, "time": times}).encode(), CONTENT_TYPE

    def archive_hash(self, data: bytes) -> str:
        return "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()

    def archive_facts(self, data: bytes) -> ArchiveFacts:
        manifest, implicit = {}, False
        try:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
                size = 0
                for count, member in enumerate(tar):
                    size += member.size
                    if count > MAX_MEMBERS or size > MAX_UNPACKED:
                        raise Unreadable("too large when unpacked")
                    inside = member.name.partition("/")[2]  # the installer strips the first folder, whatever its name
                    if inside == IMPLICIT_BUILD:
                        implicit = True
                    if inside == "package.json" and member.isfile() and member.size <= MAX_MANIFEST:
                        manifest = _object(tar.extractfile(member).read())  # type: ignore[union-attr]
        except (tarfile.TarError, gzip.BadGzipFile, EOFError, OSError, zlib.error) as error:
            raise Unreadable("not a gzipped tar") from error
        if not manifest:
            raise Unreadable("no manifest")
        return ArchiveFacts(implicit or _runs_scripts(manifest), tuple(sorted(n for n in _sub(manifest, "dependencies") if self.name_ok(n))))

    def archive_metadata(self, data: bytes) -> bytes:
        raise Unreadable("npm serves no such document")

    def order(self, version: str) -> tuple:
        return versions.order(version)

    def in_range(self, version: str, wanted: str) -> bool:
        return versions.in_range(version, wanted)

    def refusal(self, code: str, message: str) -> bytes:
        return json.dumps({"error": f"{code}: {message}"}).encode()  # npm prints `error`
