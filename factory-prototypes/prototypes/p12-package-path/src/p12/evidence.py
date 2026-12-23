"""What the approval card says about use and upkeep (Z1; 0150): plain values from the registry and the code host.

The repository link is the package's own claim, so the first line about it says whether that repository names the
package. A value that can't be fetched is shown as that, never as zero and never left out.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TypeVar

from adapters.code_host.interface import CodeHost, Repository
from adapters.code_host.interface import Unreadable as HostUnreadable
from adapters.registry.interface import PackageEvidence, PackageFacts, Unreadable, Usage
from factory import events as ev
from p12.rules import instant
from p12.upstream import NotThere, Unavailable

NOT_FETCHED = "could not be fetched"
NOT_GIVEN = "not given by the registry"
NOTHING_THERE = "the link leads to nothing public"
NO_LINK = "the package gives no link to a code host Z1 can read"
ON_LIST = "place "
NAMES_IT, NAMES_ANOTHER, NO_MANIFEST = "yes, in its own manifest file", "NO, its manifest file names", "no manifest found where one is expected"
NOT_LISTED = "the code host lists nothing for this account"
CLOSED_DAYS = 90
PUBLISHERS_ASKED, SHOWN = 2, 3
Line = tuple[str, str]
T = TypeVar("T")


@dataclass(frozen=True)
class MostUsed:
    """One ecosystem's download list, most used first. `downloads` is empty when the list gives no counts."""
    places: dict[str, int] = field(default_factory=dict)
    downloads: dict[str, int] = field(default_factory=dict)

    @classmethod
    def of(cls, names: list[str], downloads: dict[str, int] | None = None) -> MostUsed:
        return cls({n: i for i, n in enumerate(names, 1)}, downloads or {})

    def text(self, name: str) -> str:
        if name in self.places:
            return f"{ON_LIST}{self.places[name]:,} of the {len(self.places):,} most used names"
        least = f"; the last of them has {min(self.downloads.values()):,} in 30 days" if self.downloads else ""
        return f"not among the {len(self.places):,} most used names{least}"


@dataclass
class Evidence:
    form: PackageEvidence
    host: CodeHost
    get: Callable[[str], bytes]
    most_used: MostUsed
    now: dt.datetime

    def _ask(self, url: str, read: Callable[[bytes], T], missing: T) -> tuple[T, str]:
        """(what was read, why not)."""
        try:
            return read(self.get(url)), ""
        except NotThere:
            return missing, NOTHING_THERE
        except Unavailable as error:
            return missing, NOT_LISTED if str(error) == f"{ev.FETCH_HTTP_STATUS} {self.host.unlisted_status}" else NOT_FETCHED
        except (Unreadable, HostUnreadable):
            return missing, NOT_FETCHED

    def lines(self, facts: PackageFacts, document: bytes) -> tuple[Line, ...]:
        return (*self._use(facts.name), *self._publishers(facts.name, document),
                ("Deprecated", "yes, by its publisher" if self.form.deprecated(document) else "no"),
                ("Repository", f"{facts.repository}  (as the package states it)" if facts.repository else NOT_GIVEN), *self._repository(facts, document))

    def _use(self, name: str) -> list[Line]:
        place, url = self.most_used.text(name), self.form.search_url(name)
        if not url:
            count = self.most_used.downloads.get(name)
            return [("Downloads", f"{count:,} in 30 days; {place}" if count is not None else place), ("Dependents", NOT_GIVEN)]
        found, why = self._ask(url, self.form.usages, ())
        mine = next((u for u in found if u.name == name), None)
        if mine is None:
            why = why or "not in the registry's search"
            return [("Downloads", f"{why}; {place}"), ("Dependents", why)]
        return [("Downloads", f"{mine.downloads:,} in the last month; {place}"), ("Dependents", f"{mine.dependents:,} packages")]

    def _publishers(self, name: str, document: bytes) -> list[Line]:
        accounts = self.form.publishers(document)
        if not accounts:
            return [("Published by", NOT_GIVEN)]
        listed = ", ".join(accounts[:SHOWN]) + (f" and {len(accounts) - SHOWN} more" if len(accounts) > SHOWN else "")
        rows, others, whys = [("Published by", listed)], [], []
        for account in accounts[:PUBLISHERS_ASKED]:
            url = self.form.published_by_url(account)
            if not url:
                return [*rows, ("Their other work", NOT_GIVEN)]
            found, why = self._ask(url, self.form.usages, ())
            others += [u for u in found if u.name != name]
            whys += [why] if why else []
        best = max(others, key=lambda u: u.downloads, default=Usage("", 0, 0))
        text = f"most used is {best.name}, {best.downloads:,} downloads in the last month" if best.name else (whys[0] if whys else "no other package")
        return [*rows, ("Their other work", text)]

    def _repository(self, facts: PackageFacts, document: bytes) -> list[Line]:
        link = self.host.repository_of(facts.repository)
        if not link:
            return [("Code host", NO_LINK)]
        found, why = self._ask(self.host.repository_url(link), self.host.repository, Repository("", 0, "", "", 0, False, False))
        if why:
            return [("Code host", why)]
        name = found.name  # what the host calls it now: a renamed repository answers under its new name
        rows = [("Names this package", self._stated(name, self.form.folder(document), facts.name)),
                ("Stars", f"{found.stars:,}; repository made {self._days(found.created)} days ago, last push {self._days(found.pushed)} days ago"
                          + ("; ARCHIVED" if found.archived else "") + ("; a copy of another repository" if found.copy else ""))]
        if name.lower() != link.lower():
            rows.insert(0, ("Now called", name))
        since = (self.now - dt.timedelta(days=CLOSED_DAYS)).date().isoformat()
        closed, why = self._ask(self.host.closed_issues_url(name, since), self.host.total, 0)
        rows.append(("Issues", f"{why or f'{closed:,}'} closed in {CLOSED_DAYS} days; {found.open_items:,} issues and proposed changes open"))
        listed, why = self._ask(self.host.contributors_url(name), self.host.contributors, ())
        people = [c for c in listed if not c.robot]
        if why or not people:
            return [*rows, ("Contributors", why or "none listed")]
        count = f"{len(people)}" if len(listed) < self.host.contributors_listed else f"{len(people)} or more"
        rows.append(("Contributors", f"{count}; most active: " + ", ".join(f"{p.account} ({p.commits:,} commits)" for p in people[:SHOWN])))
        first = people[0].account
        owned, why = self._ask(self.host.owned_url(first), self.host.owned, ())
        other = next((r for r in owned if r.name.lower() != name.lower() and not r.copy), None)
        return [*rows, (f"Also by {first}", why or (f"{other.name}, {other.stars:,} stars" if other else "no other repository"))]

    def _stated(self, repository: str, folder: str, wanted: str) -> str:
        """Whether the repository's own manifest names the package. The first manifest that gives a name decides."""
        failed = ""
        for path in self.form.manifests:
            path = f"{folder}/{path}" if folder else path
            text, why = self._ask(self.host.file_url(repository, path), self.host.file, "")
            failed = failed or (why if why == NOT_FETCHED else "")
            stated = self.form.stated_name(path, text)
            if stated:
                return NAMES_IT if stated == wanted else f"{NAMES_ANOTHER} {stated}"
        return failed or NO_MANIFEST

    def _days(self, stamp: str) -> int:
        return max(0, (self.now - instant(stamp)).days)
