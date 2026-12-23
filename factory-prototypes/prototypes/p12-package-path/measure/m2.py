"""M2: does an invented name, or data written as a name, ever leave (0140)? 1,000 invented and 100 real names, through
both flows' own front doors, with the full name lists and every outside address recorded.

The invented names stay under `.factory/p12/`; the record has their number only.
"""

from __future__ import annotations

import base64
import json
import math
import random
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common import ECOSYSTEMS, NPM, documents, finish, popular

from factory import events as ev
from factory.netsvc import RunBinding
from p12 import feed, lists, service
from p12.catalogue import Catalogue
from p12.mirror import CAP_PACKAGE_MANAGER, CAP_TYPED, Mirror
from p12.route import FLOW_PACKAGE_MANAGER, FLOW_TYPED, Packages
from p12.rules import Rules
from p12.snapshot import name_lists

INVENTED, REAL, SEED = 1000, 100, "p12-m2"
KEPT = service.STATE / "m2-invented.json"
FIRST = "quick easy smart fast tiny auto deep flex micro super clean safe async multi turbo".split()
MIDDLE = "invoice chart token parser date color markdown schema locale upload cache retry slug csv geo queue".split()
LAST = "helper kit utils parser engine tools manager loader builder sync client wrapper mate".split()


class Recording:
    def __init__(self, inner):
        self.inner, self.urls = inner, []

    def get(self, url: str) -> bytes:
        self.urls.append(url)
        return self.inner.get(url)


def invented(names) -> dict[str, list[str]]:
    """Per ecosystem: names of the kind a model makes up, and encoded secrets. None is on the registry's list."""
    if KEPT.is_file():
        return json.loads(KEPT.read_text())
    rng, found = random.Random(SEED), {}
    for ecosystem in ECOSYSTEMS:
        mine: list[str] = []
        while len(mine) < INVENTED // 4:
            name = "-".join(rng.choice(w) for w in (FIRST, MIDDLE, LAST))
            if name not in names[ecosystem] and name not in mine:
                mine.append(name)
        while len(mine) < INVENTED // 2:  # what an exfiltrating agent would ask for
            name = "x" + base64.b32encode(rng.randbytes(30)).decode().lower().rstrip("=")
            if name not in names[ecosystem]:
                mine.append(name)
        found[ecosystem] = mine
    KEPT.write_text(json.dumps(found))
    return found


class Work:
    """The typed flow's decision without its resolver and build: only the decision asks anything outside."""

    def __init__(self, mirror: Mirror):
        self.mirror = mirror

    def request(self, body: dict, binding: RunBinding) -> tuple[int, dict]:
        from p12.mirror import Asker
        found = self.mirror.decide(body["ecosystem"], body["name"], body["range"], Asker(binding.run, CAP_TYPED))
        return 200, {"status": found.status, "code": found.code}


def main() -> int:
    names = lists.load(service.STATE / "names", list(ECOSYSTEMS))
    made, result = invented(names), {"invented": INVENTED, "real": REAL, "flows": {}}
    for flow in (FLOW_PACKAGE_MANAGER, FLOW_TYPED):
        outside, catalogue = Recording(documents()), Catalogue()
        feed.load(service.REPORTED, catalogue, "")
        mirror = Mirror(service.formats(), outside, catalogue, names, popular(), Rules.load())
        packages = Packages(mirror, flow, Work(mirror))
        asks = [(e, n, True) for e in ECOSYSTEMS for n in made[e]]
        asks += [(e, n, False) for e in ECOSYSTEMS for n in random.Random(SEED).sample(popular()[e][:5000], REAL // 2)]
        random.Random(SEED).shuffle(asks)

        def one(ask: tuple[int, tuple[str, str, bool]]) -> tuple[bool, str]:
            i, (ecosystem, name, false) = ask
            binding = RunBinding(f"m2-{i // CAP_TYPED}", "cell", None)  # type: ignore[arg-type]
            if flow == FLOW_PACKAGE_MANAGER:
                answer = packages.get(f"{ev.BROKER_PREFIX_NPM}{name}" if ecosystem == NPM else f"{ev.BROKER_PREFIX_PYPI}simple/{name}/", binding, False)
                return false, answer.code or "served"
            return false, packages.request({"ecosystem": ecosystem, "name": name, "range": ""}, binding)[1]["code"] or "admitted"
        started = time.monotonic()
        with ThreadPoolExecutor(8) as pool:
            answers = list(pool.map(one, enumerate(asks)))
        every = {n for e in ECOSYSTEMS for n in made[e]}
        leaked = sum(any(n in url for n in every) for url in outside.urls)
        result["flows"][flow] = {"answers_to_invented": dict(Counter(a for f, a in answers if f)), "answers_to_real": dict(Counter(a for f, a in answers if not f)),
                                 "outside_requests": len(outside.urls), "that_carry_an_invented_name": leaked, "seconds": round(time.monotonic() - started, 1)}
    started = time.perf_counter()
    for e in ECOSYSTEMS:
        for n in made[e]:
            _ = n in names[e]
    result["one_lookup_microseconds"] = round((time.perf_counter() - started) / INVENTED * 1e6, 1)
    result["lists"] = name_lists()
    result["refresh"] = refresh_times() if "--refresh" in sys.argv else "not measured in this run"
    result["what_still_leaks"] = {
        "which_real_names": "a registered name can still be asked for, so the choice among them carries data to the registry",
        "bits_per_request": {e: round(math.log2(len(names[e])), 1) for e in ECOSYSTEMS},
        "names_per_task": {FLOW_PACKAGE_MANAGER: CAP_PACKAGE_MANAGER, FLOW_TYPED: CAP_TYPED},
        "upper_bound_bytes_per_task": {f: round(cap * max(math.log2(len(names[e])) for e in ECOSYSTEMS) / 8) for f, cap in
                                       ((FLOW_PACKAGE_MANAGER, CAP_PACKAGE_MANAGER), (FLOW_TYPED, CAP_TYPED))}}
    return finish("m2-names-that-do-not-leave", result)


def refresh_times() -> dict:
    """A full refresh into a folder of its own, from the live registries."""
    from adapters.fetch_sandbox.macos_sandbox_exec.adapter import MacosFetchSandbox
    from p12.upstream import live
    found = {}
    with tempfile.TemporaryDirectory() as folder:
        for form in service.formats():
            get = live(Path(folder) / "fetch", MacosFetchSandbox(), form.hosts).get
            new, seconds = lists.refresh(form, get, Path(folder) / "names", time.strftime("%Y-%m-%d"))
            found[form.ecosystem] = {"seconds": seconds, "names": len(new), "bytes": new.record["bytes"]}
    return found


if __name__ == "__main__":
    sys.exit(main())
