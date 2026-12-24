"""Fetches the full name lists from the registries (0140), and makes the file of reported versions from the feed's export
(0148 point 2). The export itself is a dated input the operator's machine keeps; nothing here downloads it."""

from __future__ import annotations

import sys
import time

from common import service

from adapters.fetch_sandbox.macos_sandbox_exec.adapter import MacosFetchSandbox
from p12 import feed, lists
from p12.upstream import live


def main() -> int:
    for form in service.formats():
        found, seconds = lists.refresh(form, live(service.STATE / "fetch-lists", MacosFetchSandbox(), form.hosts).get, service.STATE / "names", time.strftime("%Y-%m-%d"))
        print(form.ecosystem, len(found), "names in", seconds, "s")
    return feed.main()


if __name__ == "__main__":
    sys.exit(main())
