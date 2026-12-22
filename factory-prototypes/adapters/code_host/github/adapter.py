"""GitHub's public REST interface, without an account or a token (0150). 60 requests an hour, 10 searches a minute."""

from __future__ import annotations

import base64
import binascii
import json
import re
from urllib.parse import quote

from adapters.code_host.interface import Contributor, Repository, Unreadable

HOST = "api.github.com"
LINK = re.compile(r"https://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}?)(?:\.git)?(?:/.*)?")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}")
ACCOUNT = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}")
ROBOT = "Bot"
DATE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
ROBOT_MARK = "[bot]"
MAX_FILE = 1024 * 1024


def _json(document: bytes, kind: type):
    try:
        found = json.loads(document)
    except (ValueError, RecursionError) as error:
        raise Unreadable("not JSON") from error
    if not isinstance(found, kind):
        raise Unreadable("not the expected shape")
    return found


def _count(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise Unreadable("a count is missing")
    return value


def _date(value: object) -> str:
    if not isinstance(value, str) or not DATE.fullmatch(value):
        raise Unreadable("a date is missing")
    return value


class GitHub:
    hosts = frozenset({HOST})
    contributors_listed = 100
    unlisted_status = 422

    def repository_of(self, link: str) -> str:
        match = LINK.fullmatch(link)
        return match[1] if match else ""

    def repository_url(self, repository: str) -> str:
        return f"https://{HOST}/repos/{repository}"

    def contributors_url(self, repository: str) -> str:
        return f"{self.repository_url(repository)}/contributors?per_page={self.contributors_listed}"

    def closed_issues_url(self, repository: str, since: str) -> str:
        return f"https://{HOST}/search/issues?q=repo:{repository}+type:issue+closed:%3E%3D{since}&per_page=1"

    def file_url(self, repository: str, path: str) -> str:
        return f"{self.repository_url(repository)}/contents/{quote(path)}"

    def owned_url(self, account: str) -> str:
        return f"https://{HOST}/search/repositories?q=user:{account}&sort=stars&order=desc&per_page=3"

    def _repository(self, row: object) -> Repository:
        if not isinstance(row, dict) or not isinstance(row.get("full_name"), str) or not NAME.fullmatch(row["full_name"]):
            raise Unreadable("no repository name")
        return Repository(row["full_name"], _count(row.get("stargazers_count")), _date(row.get("created_at")), _date(row.get("pushed_at")),
                          _count(row.get("open_issues_count")), row.get("archived") is True, row.get("fork") is True)

    def repository(self, document: bytes) -> Repository:
        return self._repository(_json(document, dict))

    def contributors(self, document: bytes) -> tuple[Contributor, ...]:
        return tuple(Contributor(r["login"], _count(r.get("contributions")), r.get("type") == ROBOT) for r in _json(document, list)
                     if isinstance(r, dict) and isinstance(r.get("login"), str) and ACCOUNT.fullmatch(r["login"].removesuffix(ROBOT_MARK)))

    def total(self, document: bytes) -> int:
        return _count(_json(document, dict).get("total_count"))

    def file(self, document: bytes) -> str:
        found = _json(document, dict)
        if found.get("encoding") != "base64" or not isinstance(found.get("content"), str) or len(found["content"]) > 2 * MAX_FILE:
            raise Unreadable("not a file of a usable size")
        try:
            return base64.b64decode(found["content"]).decode()
        except (binascii.Error, UnicodeDecodeError) as error:
            raise Unreadable("not a text file") from error

    def owned(self, document: bytes) -> tuple[Repository, ...]:
        rows = _json(document, dict).get("items")
        if not isinstance(rows, list):
            raise Unreadable("no list")
        return tuple(self._repository(r) for r in rows)
