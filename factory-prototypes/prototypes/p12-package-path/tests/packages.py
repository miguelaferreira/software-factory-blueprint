"""Synthetic packages the unit tests share. Ages are in days before NOW."""

import datetime as dt

from conftest import NOW
from p12.testregistry import NPM, PYPI, Package, Registry, Release

PLAIN = "zzfx-plain"  # aged, several releases, the newest two days old
FRESH = "zzfx-fresh"  # the whole package is five days old
SCRIPTED = "zzfx-scripted"  # the newest version runs an install script
HIDDEN = "zzfx-hidden"  # the archive has a build file the registry's document doesn't mention
SOURCE = "zzfx-source"  # PyPI: the newest version is source only
LOOKALIKE = "zzfx-plian"
SECRET = "c2VjcmV0LXRva2Vu"
RESERVED_PREFIX = "zzco-"
RESERVED = f"{RESERVED_PREFIX}billing"
OLD, MIDDLE, YOUNG = "1.0.0", "1.1.0", "1.2.0"
POPULAR = {NPM: [PLAIN], PYPI: [PLAIN]}
BUILD_FILE = "binding.gyp"


def ago(days: float) -> str:
    return (NOW - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def packages(ecosystem: str) -> list[Package]:
    def releases(last: Release) -> tuple[Release, ...]:
        return Release(OLD, ago(400)), Release(MIDDLE, ago(200)), last
    found = [Package(ecosystem, PLAIN, releases(Release(YOUNG, ago(2)))),
             Package(ecosystem, FRESH, (Release(OLD, ago(5)), Release(MIDDLE, ago(5)))),
             Package(ecosystem, LOOKALIKE, releases(Release(YOUNG, ago(100)))),
             Package(ecosystem, RESERVED, releases(Release(YOUNG, ago(100))))]
    if ecosystem == NPM:
        found += [Package(NPM, SCRIPTED, releases(Release(YOUNG, ago(100), scripts={"postinstall": "node index.js"}))),
                  Package(NPM, HIDDEN, releases(Release(YOUNG, ago(100), files={BUILD_FILE: "{}"})))]
    else:
        found += [Package(PYPI, SOURCE, releases(Release(YOUNG, ago(100), source_only=True)))]
    return found


REGISTRY = Registry(packages(NPM) + packages(PYPI))
