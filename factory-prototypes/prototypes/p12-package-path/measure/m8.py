"""M8, the replay: how many operator prompts each setting of rule 10 would have caused (0143), from manifest history.

The history is the one registries keep: the manifest of every release of the last year, for M4's 24 projects. A release
gathers many merged changes, so this counts prompts per project and year. Prompts per 100 merged changes need the
projects' own git history.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from concurrent.futures import ThreadPoolExecutor

from common import ECOSYSTEMS, NPM, SNAPSHOT, documents, finish, share, spread
from trees import FORMS, NPM_FIELDS, OUTSIDE_AT_ONCE, PLAIN_NPM, REQUIREMENT, TOGETHER_DAYS, choose, facts_of, newest

from adapters.registry.interface import Unreadable
from p12.rules import NEW_TO_FACTORY, NEW_TO_REPOSITORY, RULES_ALONE, Rules, instant, visible
from p12.snapshot import DATE
from p12.upstream import NotThere, Unavailable

YEAR = dt.timedelta(days=365)
ADDED = SNAPSHOT / "m8-added.json"  # the names real projects added: the honest requests of the operator's test are drawn from them


def direct(ecosystem: str, name: str, version: str, document: bytes, get) -> dict[str, str]:
    """The names a release's own manifest lists, extras and development groups included, with their ranges."""
    form = FORMS[ecosystem]
    if ecosystem == NPM:
        body = json.loads(document)["versions"][version]
        return {k: w for f in NPM_FIELDS for k, w in (body.get(f) or {}).items() if form.name_ok(k) and isinstance(w, str) and PLAIN_NPM.fullmatch(w)}
    try:
        info = json.loads(get(f"https://pypi.org/pypi/{name}/{version}/json")).get("info") or {}
    except (NotThere, Unavailable):
        return {}
    return {form.normalise(m[1]): m[3].strip() for line in info.get("requires_dist") or [] if (m := REQUIREMENT.match(line)) and "@" not in line}


def history(project: dict, get) -> list[tuple[dt.datetime, dict[str, str]]]:
    """(time, manifest) of each release of the last year, in order, after the one that was newest when the year began."""
    form, name = FORMS[project["ecosystem"]], project["name"]
    document = get(form.metadata_url(name))
    facts, end = form.facts(name, document), instant(DATE)
    dated = sorted((instant(r.published), r.version) for r in facts.releases.values() if r.published and not r.prerelease and not r.removed and instant(r.published) <= end)
    before = [r for r in dated if r[0] < end - YEAR][-1:]
    return [(when, direct(form.ecosystem, name, v, document, get)) for when, v in before + [r for r in dated if r[0] >= end - YEAR]]


def held(ecosystem: str, name: str, wanted: str, when: dt.datetime, rules: Rules, get) -> str:
    """Why the rules alone would have stopped this name on that day, so that an operator is asked anyway."""
    try:
        facts = facts_of(ecosystem, name, get)
    except (Unreadable, ValueError):
        facts = None
    if facts is None:
        return "not-there-now"
    there = visible(facts, when)
    ages = sorted((when - instant(r.published)).days for r in there.values())
    if not ages or ages[-1] < rules.history_days or len(ages) < rules.min_releases:
        return "name-history"
    try:
        if newest(FORMS[ecosystem], facts, wanted, when, rules.cooldown_days):
            return ""
        version = newest(FORMS[ecosystem], facts, wanted, when)
        together = bool(version) and when - instant(facts.releases[version].published) <= dt.timedelta(days=TOGETHER_DAYS)
        return "cooldown-on-a-package-released-with-the-project" if together else "cooldown"
    except ValueError:
        return ""


def main() -> int:
    get, rules, result, added_names = documents().get, Rules.load(), {}, []
    projects = choose()
    with ThreadPoolExecutor(OUTSIDE_AT_ONCE) as pool:
        histories = list(pool.map(lambda p: history(p, get), projects))
    for ecosystem in ECOSYSTEMS:
        mine = [(p["name"], h) for p, h in zip(projects, histories) if p["ecosystem"] == ecosystem and h]
        in_factory = {n for _, h in mine for n in h[0][1]}  # what the factory's repositories use when the year begins
        in_repository = {name: set(h[0][1]) for name, h in mine}
        prompts, stopped, per_project = {NEW_TO_REPOSITORY: 0, NEW_TO_FACTORY: 0}, {}, dict.fromkeys(in_repository, 0)
        steps = sorted(((when, name, manifest) for name, h in mine for when, manifest in h[1:]), key=lambda s: s[:2])
        for when, project, manifest in steps:
            for name in sorted(set(manifest) - in_repository[project]):
                in_repository[project].add(name)
                prompts[NEW_TO_REPOSITORY] += 1
                per_project[project] += 1
                prompts[NEW_TO_FACTORY] += name not in in_factory
                in_factory.add(name)
                why = held(ecosystem, name, manifest[name], when, rules, get)
                stopped[why] = stopped.get(why, 0) + 1
                added_names += [] if why else [{"ecosystem": ecosystem, "name": name, "when": when.isoformat()}]
        added = prompts[NEW_TO_REPOSITORY]
        result[ecosystem] = {
            "projects": len(mine), "releases": len(steps), "names_added": added,
            "prompts_in_a_year": {RULES_ALONE: 0} | prompts, "names_added_per_project": spread(list(per_project.values())),
            "releases_that_add_a_name": share(len({(w, p) for w, p, m in steps if _adds(p, w, mine)}), len(steps)),
            "of_the_added_names_the_rules_stop": {k: v for k, v in stopped.items() if k}, "share_the_rules_stop": share(added - stopped.get("", 0), added)}
    ADDED.write_text(json.dumps(added_names))
    result["note"] = "npm manifests include development dependencies; a published Python package lists only what its users can install, extras included"
    return finish("m8-prompt-replay", result)


def _adds(project: str, when: dt.datetime, mine: list) -> bool:
    seen: set[str] = set()
    for at, manifest in dict(mine)[project]:
        if at == when:
            return bool(set(manifest) - seen)
        seen |= set(manifest)
    return False


if __name__ == "__main__":
    sys.exit(main())
