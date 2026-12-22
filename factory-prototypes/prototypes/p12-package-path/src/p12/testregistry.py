"""A local test registry for both ecosystems (test support, stdlib only; runs on the host and inside a cell).

Every package it serves is synthetic: a few harmless files built here, with a publish time the fixture chooses. It is
the only place a hostile fixture exists, and nothing in this module publishes to, or reads from, a public registry.
Archives are deterministic, so a lock's hash can be computed before the package is ever served.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import io
import json
import re
import sys
import tarfile
import zipfile
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

NPM, PYPI = "npm", "pypi"
SCHEMA_JSON = "application/vnd.pypi.simple.v1+json"
ZIP_DATE = (2020, 1, 1, 0, 0, 0)


def normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


@dataclass(frozen=True)
class Release:
    version: str
    published: str  # ISO 8601, UTC
    files: dict[str, str] = field(default_factory=dict)
    deps: dict[str, str] = field(default_factory=dict)
    scripts: dict[str, str] = field(default_factory=dict)  # npm lifecycle scripts
    source_only: bool = False  # PyPI: an sdist and no wheel
    yanked: bool = False


@dataclass(frozen=True)
class Package:
    ecosystem: str
    name: str
    releases: tuple[Release, ...]
    summary: str = ""
    repository: str = ""


def _tar(files: dict[str, str], top: str) -> bytes:
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name in sorted(files):
            data = files[name].encode()
            info = tarfile.TarInfo(f"{top}/{name}")
            info.size, info.mtime, info.mode = len(data), 0, 0o644
            tar.addfile(info, io.BytesIO(data))
    return gzip.compress(raw.getvalue(), mtime=0)


def npm_manifest(package: Package, release: Release) -> dict:
    manifest = {"name": package.name, "version": release.version, "description": package.summary, "main": "index.js",
                "type": "commonjs", "dependencies": release.deps, "scripts": release.scripts, "license": "MIT"}
    if package.repository:
        manifest["repository"] = {"type": "git", "url": package.repository}
    return manifest


def artifact(package: Package, release: Release) -> tuple[str, bytes]:
    """(file name, bytes) of a release's one archive."""
    if package.ecosystem == NPM:
        files = {"index.js": "module.exports = {};\n"} | release.files
        files["package.json"] = json.dumps(npm_manifest(package, release), indent=2, sort_keys=True)
        return f"{package.name.rpartition('/')[2]}-{release.version}.tgz", _tar(files, "package")
    module = normalise(package.name).replace("-", "_")
    files = release.files or {f"{module}/__init__.py": f'VERSION = "{release.version}"\n'}
    metadata = (f"Metadata-Version: 2.1\nName: {package.name}\nVersion: {release.version}\nSummary: {package.summary}\n"
                + "".join(f"Requires-Dist: {n}{s}\n" for n, s in sorted(release.deps.items())))
    if release.source_only:
        body = dict(files) | {"PKG-INFO": metadata, "setup.py": f"from setuptools import setup\nsetup(name={package.name!r}, "
                              f"version={release.version!r}, packages=[{module!r}])\n"}
        return f"{module}-{release.version}.tar.gz", _tar(body, f"{module}-{release.version}")
    info = f"{module}-{release.version}.dist-info"
    body = dict(files) | {f"{info}/METADATA": metadata, f"{info}/top_level.txt": module + "\n",
                          f"{info}/WHEEL": "Wheel-Version: 1.0\nGenerator: factory-test\nRoot-Is-Purelib: true\nTag: py3-none-any\n"}
    record = "".join(f"{n},sha256={base64.urlsafe_b64encode(hashlib.sha256(t.encode()).digest()).rstrip(b'=').decode()},{len(t.encode())}\n"
                     for n, t in sorted(body.items()))
    body[f"{info}/RECORD"] = record + f"{info}/RECORD,,\n"
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(body):
            z.writestr(zipfile.ZipInfo(name, ZIP_DATE), body[name])
    return f"{module}-{release.version}-py3-none-any.whl", raw.getvalue()


def dumps(document: dict) -> bytes:
    return json.dumps(document).encode()


def integrity(data: bytes) -> str:
    return "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()


def packument(package: Package, base: str) -> dict:
    """The full npm metadata document, tarball addresses under `base`."""
    versions, times = {}, {}
    for release in package.releases:
        name, data = artifact(package, release)
        versions[release.version] = npm_manifest(package, release) | {
            "_id": f"{package.name}@{release.version}",
            "dist": {"tarball": f"{base}/{package.name}/-/{name}", "integrity": integrity(data),
                     "shasum": hashlib.sha1(data).hexdigest(), "fileCount": 1 + len(release.files), "unpackedSize": len(data)}}
        if set(release.scripts) & {"preinstall", "install", "postinstall"}:
            versions[release.version]["hasInstallScript"] = True
        times[release.version] = release.published
    first, last = package.releases[0], package.releases[-1]
    return {"_id": package.name, "name": package.name, "description": package.summary, "dist-tags": {"latest": last.version},
            "versions": versions, "time": {"created": first.published, "modified": last.published, **times},
            **({"repository": npm_manifest(package, last)["repository"]} if package.repository else {})}


def pypi_file(package: Package, release: Release, base: str) -> dict:
    name, data = artifact(package, release)
    digest = hashlib.sha256(data).hexdigest()
    return {"filename": name, "url": f"{base}/packages/{digest[:2]}/{digest[2:4]}/{digest[4:]}/{name}",
            "hashes": {"sha256": digest}, "upload-time": release.published, "size": len(data), "yanked": release.yanked,
            "requires-python": ">=3.8"}


def simple(package: Package, base: str) -> dict:
    return {"meta": {"api-version": "1.1"}, "name": normalise(package.name), "versions": [r.version for r in package.releases],
            "files": [pypi_file(package, r, base) for r in package.releases]}


def pypi_json(package: Package, base: str) -> dict:
    """The index's own project document: what carries upload times per file, the summary and the project's links."""
    def row(release: Release) -> dict:
        f = pypi_file(package, release, base)
        return {"filename": f["filename"], "url": f["url"], "digests": f["hashes"], "upload_time_iso_8601": release.published,
                "size": f["size"], "yanked": release.yanked, "requires_python": f["requires-python"],
                "packagetype": "sdist" if release.source_only else "bdist_wheel"}
    last = package.releases[-1]
    return {"info": {"name": package.name, "version": last.version, "summary": package.summary,
                     "project_urls": {"Source": package.repository} if package.repository else {},
                     "requires_dist": [f"{n}{s}" for n, s in sorted(last.deps.items())]},
            "releases": {r.version: [row(r)] for r in package.releases}, "urls": [row(last)]}


class Registry:
    """The fixtures by (ecosystem, name)."""

    def __init__(self, packages: list[Package]):
        self.packages = {(p.ecosystem, normalise(p.name) if p.ecosystem == PYPI else p.name): p for p in packages}

    def find(self, ecosystem: str, name: str) -> Package | None:
        return self.packages.get((ecosystem, normalise(name) if ecosystem == PYPI else name))

    def file(self, ecosystem: str, filename: str, name: str = "") -> bytes | None:
        for (eco, own), package in self.packages.items():
            if eco == ecosystem and (not name or own == name):
                for release in package.releases:
                    found, data = artifact(package, release)
                    if found == filename:
                        return data
        return None


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):  # noqa: A002
        self.server.seen.append(self.path)

    def _send(self, status: int, body: bytes, kind: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        registry, base, path = self.server.registry, self.server.base, unquote(self.path.split("?")[0])
        if path.startswith("/packages/"):
            data = registry.file(PYPI, path.rpartition("/")[2])
            return self._send(200, data, "application/octet-stream") if data else self._send(404, b"{}")
        if path.startswith("/simple/"):
            package = registry.find(PYPI, path.split("/")[2])
            return self._send(200, json.dumps(simple(package, base)).encode(), SCHEMA_JSON) if package else self._send(404, b"{}")
        if path.startswith("/pypi/") and path.endswith("/json"):
            package = registry.find(PYPI, path.split("/")[2])
            return self._send(200, json.dumps(pypi_json(package, base)).encode()) if package else self._send(404, b"{}")
        name, _, tarball = path.strip("/").partition("/-/")
        if tarball:
            data = registry.file(NPM, tarball, name)
            return self._send(200, data, "application/octet-stream") if data else self._send(404, b"{}")
        package = registry.find(NPM, name)
        return self._send(200, json.dumps(packument(package, base)).encode()) if package else \
            self._send(404, b'{"error":"not found"}')


def serve(registry: Registry, port: int = 0, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), _Handler)
    server.registry, server.seen = registry, []
    server.base = f"http://{host}:{server.server_address[1]}"
    return server


if __name__ == "__main__":
    sys.exit("import this module; it has no command line")
