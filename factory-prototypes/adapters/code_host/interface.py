"""Code host contract (capability: what a public code host says about a repository; 0150).

An adapter names addresses and reads answers. It opens no connection and decides nothing. Answers are remote content:
numbers, dates and names that match a pattern leave an adapter; descriptions and other free text do not. Stars can be
bought, and a contributor is whoever a commit's e-mail address belongs to.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class Unreadable(ValueError):
    """An answer that isn't in the host's format. Its content is not repeated in the message."""


@dataclass(frozen=True)
class Repository:
    name: str  # `owner/name`, as the host has it now
    stars: int
    created: str  # ISO 8601, UTC
    pushed: str
    open_items: int  # issues and proposed changes together
    archived: bool
    copy: bool  # a copy of another repository


@dataclass(frozen=True)
class Contributor:
    account: str
    commits: int
    robot: bool = False


class CodeHost(Protocol):
    hosts: frozenset[str]  # the only hosts its addresses may name
    contributors_listed: int  # the most one answer names
    unlisted_status: int  # how it answers a search in an account that is gone or not public

    def repository_of(self, link: str) -> str:
        """`owner/name` of a link to this host, or "" for any other link."""
        ...

    def repository_url(self, repository: str) -> str:
        ...

    def contributors_url(self, repository: str) -> str:
        ...

    def closed_issues_url(self, repository: str, since: str) -> str:
        ...

    def file_url(self, repository: str, path: str) -> str:
        ...

    def owned_url(self, account: str) -> str:
        """An account's repositories, most stars first."""
        ...

    def repository(self, document: bytes) -> Repository:
        """Raises Unreadable, as the four below do."""
        ...

    def contributors(self, document: bytes) -> tuple[Contributor, ...]:
        """Most commits first."""
        ...

    def total(self, document: bytes) -> int:
        ...

    def file(self, document: bytes) -> str:
        ...

    def owned(self, document: bytes) -> tuple[Repository, ...]:
        ...
