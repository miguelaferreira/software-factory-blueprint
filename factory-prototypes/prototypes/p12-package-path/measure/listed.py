"""What rule 10's `widely-used` setting refuses and what it would have stopped (0151). No model, no archive, counts only.

Honest names: those that M8's projects added in a year and rules 1 to 9 admit, and every direct dependency those projects
had in that year. Reported names: the malware reports of 2026. Both are looked up on the lists as they are today.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from common import ECOSYSTEMS, NPM, NPM_TOP, PYPI, PYPI_LIST, SNAPSHOT, documents, finish, popular, share
from m3 import EXISTING, NEW, classify, days
from m8 import ADDED, history
from trees import FORMS, OUTSIDE_AT_ONCE, choose, facts_of

from adapters.advisory_feed.osv.adapter import OsvFeed
from p12 import backtest
from p12.rules import Popular, Rules, instant
from p12.snapshot import EXPORTS, inputs

LIST_MADE = {NPM: "2026-12-07T17:24:28Z", PYPI: "2026-12-01T06:58:41Z"}  # as the lists themselves say
EVERY = "every-version-reported"
CUTS, AGES = (2000, 5000, 10000, 15000, 0), (30, 90, 180)  # how much of the list counts (0: all of it); how old a listed name must be


def reported(ecosystem: str, listed: frozenset[str]) -> dict:
    """Reported names by kind, and how many are on the list. npm's kinds need publish times; PyPI keeps none."""
    have, kinds = backtest.rows(SNAPSHOT / backtest.FILE_TIMES) if ecosystem == NPM else {}, {}
    for report in OsvFeed().malware(EXPORTS[ecosystem], backtest.YEAR):
        name, row = FORMS[ecosystem].normalise(report.name), have.get(report.name)
        if report.withdrawn:
            continue
        found = classify(report, row) if row and row["outcome"] == backtest.READ else None
        kind = found[0] if found else EVERY if report.every_version or not report.versions else "some-versions-reported"
        kinds.setdefault(kind, {})[name] = report.published
    return {kind: {"all": share(sum(n in listed for n in names), len(names)),
                   "reported_after_the_list_was_made": share(sum(n in listed for n in late), len(late))}
            for kind, names in kinds.items() for late in [[n for n, at in names.items() if days(LIST_MADE[ecosystem], at) > 0]]}


def ages(rows: list[dict], get) -> dict:
    """How many listed names that projects added were younger than each limit on the day they were added."""
    old = [days(min((r.published for r in facts_of(row["ecosystem"], row["name"], get).releases.values() if r.published), key=instant), row["when"]) for row in rows]
    return {f"younger_than_{age}_days": sum(o < age for o in old) for age in AGES} | {"n": len(old)}


def attackers(ranked: list[str]) -> dict:
    """npm's new names that were bad from the start, by how much of the list counts and by the least age: how many the
    name rules would have admitted at some time before their report. The list was made after most of the reports."""
    place, have, rows, rules = {n: i for i, n in enumerate(ranked, 1)}, backtest.rows(SNAPSHOT / backtest.FILE_TIMES), {}, Rules.load()
    alike = Popular(ranked[:rules.popular_top], rules.affixes)
    for report in OsvFeed().malware(EXPORTS[NPM], backtest.YEAR):
        row = have.get(report.name)
        if report.withdrawn or not row or row["outcome"] != backtest.READ or not (found := classify(report, row)) or found[0] != NEW:
            continue
        releases = [t for v, t in row["times"].items() if not v.endswith(backtest.PLACEHOLDER_MARK) and instant(t) <= instant(report.published)]
        passes = len(releases) >= rules.min_releases and not alike.resembled(report.name)
        rows[report.name] = (days(found[1], report.published), passes)
    result: dict = {"names": len(rows)}
    for cut in CUTS:
        mine = [v for n, v in rows.items() if place.get(n, len(place) + 1) <= (cut or len(place))]
        result[str(cut or "all")] = {"listed": len(mine)} | {f"admitted_with_a_least_age_of_{age}_days": sum(old > age and passes for old, passes in mine) for age in AGES}
    result["no_list_at_all"] = {f"admitted_with_a_least_age_of_{age}_days": sum(old > age and passes for old, passes in rows.values()) for age in AGES}
    return result


def own(project: str, name: str) -> bool:
    """A sibling: the same scope, or a name that starts with the project's or the other way round. A guess from names alone."""
    scope = project.split("/")[0]
    return (scope.startswith("@") and name.startswith(f"{scope}/")) or name.lstrip("@").startswith(project) or project.startswith(f"{name}-")


def main() -> int:
    get, ranked = documents().get, popular()
    used = {e: frozenset(names) for e, names in ranked.items()}
    projects, added = choose(), json.loads(ADDED.read_text())
    with ThreadPoolExecutor(OUTSIDE_AT_ONCE) as pool:
        histories = list(pool.map(lambda p: history(p, get), projects))
    result: dict = {"list_sizes": {e: len(n) for e, n in used.items()}, "projects": dict(Counter(p["ecosystem"] for p in projects))}
    for ecosystem in ECOSYSTEMS:
        new = [r["name"] for r in added if r["ecosystem"] == ecosystem]
        direct = {(p["name"], n) for p, h in zip(projects, histories) if p["ecosystem"] == ecosystem for _, manifest in h for n in manifest}
        names = {n for _, n in direct}
        result[ecosystem] = {"added_in_a_year_and_not_listed": share(sum(n not in used[ecosystem] for n in new), len(new)),
                             "direct_dependencies_not_listed": share(sum(n not in used[ecosystem] for n in names), len(names)),
                             "of_these_the_project_s_own": len({n for p, n in direct if n not in used[ecosystem] and own(p, n)}),
                             "projects_that_have_one": share(len({p for p, n in direct if n not in used[ecosystem]}), len({p for p, _ in direct})),
                             "age_when_added_of_the_listed_ones": ages([r for r in added if r["ecosystem"] == ecosystem and r["name"] in used[ecosystem]], get),
                             "not_listed_by_cut": {str(cut or "all"): {"added": sum(n not in top for n in new), "direct": sum(n not in top for n in names)}
                                                   for cut in CUTS for top in [frozenset(ranked[ecosystem][:cut or None])]},
                             "reported_names_that_are_listed": reported(ecosystem, used[ecosystem])}
    result["new_malicious_names_admitted_by_cut_and_age"] = attackers(ranked[NPM])
    result["biases"] = ["the projects are widely used ones themselves", "a project's own sibling packages count as its dependencies",
                        "a reported package is usually removed within days, and a removed package drops off a download list: the reports made after the list are the fair sample"]
    return finish("m8-widely-used-only", result, inputs=inputs(*(EXPORTS[e] for e in ECOSYSTEMS), SNAPSHOT / backtest.FILE_TIMES, NPM_TOP, PYPI_LIST, ADDED))


if __name__ == "__main__":
    sys.exit(main())
