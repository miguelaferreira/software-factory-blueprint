"""Registry contract (capability: one ecosystem's package registry formats; 0138).

An adapter knows a registry's hosts and documents: it reads a metadata document into facts, writes a new document from
the admitted part of it, and names the outside address of a document or an archive. It opens no connection and decides
nothing. Registry documents are remote content: only the fields named here leave an adapter, and free text (summaries,
deprecation messages) does not.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Protocol

ASK_METADATA = "metadata"
ASK_ARCHIVE = "archive"
ASK_ARCHIVE_METADATA = "archive-metadata"  # the dependency list of one archive, served apart from it


class Unreadable(ValueError):
    """A document or archive that isn't in the registry's format. Its content is not repeated in the message."""


@dataclass(frozen=True)
class Ask:
    """What a package manager's request path means. `name` is normalised; `filename` is empty for metadata."""
    kind: str
    name: str
    filename: str = ""


@dataclass(frozen=True)
class Archive:
    filename: str
    url: str
    hash: str  # in the form the ecosystem's lock uses; "" when the registry gives none
    built: bool  # installs on the cell's platform without running code


@dataclass(frozen=True)
class Release:
    version: str
    published: str  # ISO 8601, UTC; "" when the registry gives none
    archives: tuple[Archive, ...]
    install_script: bool = False
    removed: bool = False  # yanked, or listed without an archive
    prerelease: bool = False

    @property
    def built(self) -> tuple[Archive, ...]:
        return tuple(a for a in self.archives if a.built)


@dataclass(frozen=True)
class PackageFacts:
    ecosystem: str
    name: str
    releases: dict[str, Release]
    latest: str = ""
    repository: str = ""  # an address as text, checked against a pattern; "" otherwise

    @property
    def first_published(self) -> str:
        """Of the releases the registry serves now: a name that was removed and registered again starts at zero."""
        return min((r.published for r in self.releases.values() if r.published), default="")


@dataclass(frozen=True)
class ArchiveFacts:
    install_script: bool = False
    dependencies: tuple[str, ...] = field(default=())


@dataclass(frozen=True)
class Usage:
    """What a registry's search says about one package (0150)."""
    name: str
    downloads: int  # in the last 30 days or month, as the registry counts
    dependents: int


class PackageEvidence(Protocol):
    """What an operator may want to know before a name is approved (0150). Every value is the publisher's or the
    registry's claim; names match a pattern, and free text stays in the document."""
    manifests: tuple[str, ...]  # files at a repository's root, or in the package's folder, that state its name

    def publishers(self, document: bytes) -> tuple[str, ...]:
        """The accounts that may publish the package, from its metadata document."""
        ...

    def deprecated(self, document: bytes) -> bool:
        """The publisher marked the newest release as no longer to be used."""
        ...

    def folder(self, document: bytes) -> str:
        """Where in its repository the package says it is; "" for the root or when it doesn't say."""
        ...

    def search_url(self, name: str) -> str:
        """An address that finds a package with its usage, or "" when the registry has none."""
        ...

    def published_by_url(self, account: str) -> str:
        """An address that lists an account's packages, most used first, or ""."""
        ...

    def usages(self, document: bytes) -> tuple[Usage, ...]:
        """Raises Unreadable."""
        ...

    def stated_name(self, path: str, text: str) -> str:
        """The name a manifest file gives, normalised; "" when it gives none."""
        ...


class RegistryFormat(Protocol):
    ecosystem: str
    hosts: frozenset[str]  # the only hosts its addresses may name

    def normalise(self, name: str) -> str:
        """The registry's own form of a name."""
        ...

    def name_ok(self, name: str) -> bool:
        """The normalised name is one the registry could hold."""
        ...

    def parse_path(self, path: str) -> Ask | None:
        """A request path below the ecosystem's prefix, or None for one the mirror doesn't serve."""
        ...

    def metadata_url(self, name: str) -> str:
        ...

    def every_name(self, get: Callable[[str], bytes]) -> tuple[Iterable[str], str]:
        """(every name the registry holds, normalised, and the date of the list). `get` fetches one of this registry's
        own addresses. Raises Unreadable."""
        ...

    def facts(self, name: str, document: bytes) -> PackageFacts:
        """Raises Unreadable."""
        ...

    def serve(self, document: bytes, facts: PackageFacts, admitted: frozenset[str]) -> tuple[bytes, str]:
        """(a new metadata document with the admitted versions only, its content type)."""
        ...

    def archive_hash(self, data: bytes) -> str:
        ...

    def archive_facts(self, data: bytes) -> ArchiveFacts:
        """What the archive itself says; read in memory, nothing is run. Raises Unreadable."""
        ...

    def archive_metadata(self, data: bytes) -> bytes:
        """The archive's own dependency document (ASK_ARCHIVE_METADATA). Raises Unreadable."""
        ...

    def order(self, version: str) -> tuple:
        """A sort key for versions."""
        ...

    def in_range(self, version: str, wanted: str) -> bool:
        """Whether a version is in a plain range. Used to choose an alternative; the resolver decides what installs."""
        ...

    def refusal(self, code: str, message: str) -> bytes:
        """An error body in the form the package manager shows its user."""
        ...
