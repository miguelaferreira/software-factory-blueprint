"""M5, the part without a model: how often a security fix is younger than the cooldown when its advisory appears, and
what the difference between a fix and the version before it looks like (0141).

    python m5.py            # the measurement; also writes the twenty fixes the reviewer gets, under `.factory/p12/`
"""

from __future__ import annotations

import json
import random
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict

from common import ECOSYSTEMS, SNAPSHOT, documents, finish, share, spread
from trees import FORMS, RESOLVED, Reported, Slim, facts_of

from adapters.advisory_feed.osv.adapter import OsvFeed
from p12.archdiff import NotComparable, compare, unpack
from p12.catalogue import MARK_MALICIOUS
from p12.fastpath import affected, stops
from p12.rules import EVERY_VERSION, instant
from p12.snapshot import DATE, EXPORTS, inputs
from p12.upstream import NotThere, Unavailable

YEAR_DAYS, QUARTER, COOLDOWN, FIXES, SEED = 365, 90, 7, 20, "p12-m5"
REVIEWED = SNAPSHOT / "m5-reviewed.json"  # the twenty that reach the model


def before(form, facts, fix: str) -> str:
    """The release an upgrade to the fix most likely comes from: the one just below it, of the same major version."""
    older = [v for v, r in facts.releases.items() if not r.prerelease and not r.removed and form.order(v) < form.order(fix) and v.split(".")[0] == fix.split(".")[0]]
    return max(older, key=form.order, default="")


def fixes(ecosystem: str, names: frozenset[str], get) -> list[dict]:
    """One row per advisory of the last year and package: its newest fixed version and how old that was then."""
    form, end, rows = FORMS[ecosystem], instant(DATE), []
    for advisory in OsvFeed().advisories(EXPORTS[ecosystem], names):
        if advisory.ecosystem != ecosystem or not 0 <= (end - instant(advisory.published)).days <= YEAR_DAYS:
            continue
        row = {"ecosystem": ecosystem, "advisory": advisory.id, "name": advisory.name, "published": advisory.published, "fix": max(advisory.fixes, key=form.order, default="")}
        facts = facts_of(ecosystem, advisory.name, get) if row["fix"] else None
        release = facts.releases.get(row["fix"]) if facts else None
        if release and release.published:
            row |= {"age": (instant(advisory.published) - instant(release.published)).total_seconds() / 86400, "used": before(form, facts, row["fix"])}
        row["entry"] = advisory
        rows.append(row)
    return rows


def texts(row: dict, get) -> list[dict[str, bytes]]:
    """The files of both releases, from their first archive built for the cell. Raises NotComparable if a hash is wrong."""
    form, files = FORMS[row["ecosystem"]], []
    facts = facts_of(row["ecosystem"], row["name"], get)
    for version in (row["used"], row["fix"]):
        archive = next(a for a in facts.releases[version].built if a.hash)
        data = get(archive.url)
        if form.archive_hash(data) != archive.hash:
            raise NotComparable("not the archive the registry describes")
        files.append(unpack(data))
    return files


def difference(row: dict, get, reported: Reported) -> dict:
    """Counts of what changed. Never fetches an archive of a version the feed reports."""
    ecosystem = row["ecosystem"]
    if reported.marks(ecosystem, row["name"], MARK_MALICIOUS) & {row["used"], row["fix"], EVERY_VERSION}:
        return row | {"outcome": "reported"}
    try:
        files = texts(row, get)
    except (NotThere, Unavailable, NotComparable, StopIteration) as error:
        return row | {"outcome": type(error).__name__}
    summary, _ = compare(*files)
    known = {n for r in json.loads(RESOLVED.read_text()) for n in r["packages"]}
    return {k: v for k, v in row.items() if k != "entry"} | {"outcome": "compared", "counts": summary.counts(), "stops": stops(summary, lambda n: n not in known), "summary": {k: v for k, v in asdict(summary).items() if isinstance(v, int)}}


def main() -> int:
    get, reported, result, young = Slim(documents()).get, Reported(), {}, []
    trees = json.loads(RESOLVED.read_text())
    for ecosystem in ECOSYSTEMS:
        names = frozenset(n for r in trees if r["ecosystem"] == ecosystem for n in r["packages"])
        rows = fixes(ecosystem, names, get)
        dated = [r for r in rows if "age" in r]
        held = [r for r in dated if r["age"] < COOLDOWN]
        result[ecosystem] = {
            "packages": len(names), "advisories_in_a_year": len(rows), "without_a_fixed_version": sum(not r["fix"] for r in rows),
            "fix_without_a_publish_time": sum(bool(r["fix"]) and "age" not in r for r in rows),
            "fix_younger_than_the_cooldown": share(len(held), len(dated)), "advisory_before_the_fix": sum(r["age"] < 0 for r in dated),
            "days_the_fix_would_be_held": spread([COOLDOWN - max(r["age"], 0) for r in held]), "fix_age_days": spread([r["age"] for r in dated]),
            "packages_per_tree_and_quarter": spread(per_tree(trees, ecosystem, held))}
        young += [r for r in held if r["used"]]
    unique = sorted({(r["ecosystem"], r["name"], r["fix"]): r for r in young}.values(), key=lambda r: (r["ecosystem"], r["name"], r["fix"]))
    random.Random(SEED).shuffle(unique)
    one_each = list({(r["ecosystem"], r["name"]): r for r in reversed(unique)}.values())  # one fix per package
    picked = []
    for ecosystem in ECOSYSTEMS:
        picked += [r for r in one_each if r["ecosystem"] == ecosystem][:FIXES // 2 + 14]
    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(lambda r: difference(r, get, reported), picked))
    compared = [r for e in ECOSYSTEMS for r in [x for x in rows if x["ecosystem"] == e and x["outcome"] == "compared"][:FIXES // 2]]
    clear = [r for e in ECOSYSTEMS for r in [x for x in rows if x["ecosystem"] == e and x["outcome"] == "compared" and not x["stops"]][:FIXES // 2]]
    REVIEWED.write_text(json.dumps(clear, indent=1))
    result["differences"] = {
        "compared": len(compared), "not_comparable": dict(Counter(r["outcome"] for r in rows if r["outcome"] != "compared")),
        "characters": spread([r["counts"]["characters"] for r in compared]), "files_changed_or_added": spread([r["counts"]["files_changed"] + r["counts"]["files_added"] for r in compared]),
        "lines_that_connect": spread([r["counts"]["lines_that_connect"] for r in compared]), "lines_that_start": spread([r["counts"]["lines_that_start"] for r in compared]),
        "stopped_before_the_model": share(sum(bool(r["stops"]) for r in compared), len(compared)), "stops": dict(Counter(s for r in compared for s in r["stops"])),
        "rows": [{"ecosystem": r["ecosystem"], "name": r["name"], "from": r["used"], "to": r["fix"], "advisory": r["advisory"], "age_days": round(r["age"], 1), "counts": r["counts"], "stops": r["stops"]} for r in compared]}
    result["differences"]["that_reach_the_model"] = {"found": len(clear), "characters": spread([r["counts"]["characters"] for r in clear])}
    result["note"] = "a dependency counts as not admitted when no tree of M4 has it; the fix is the advisory's newest fixed version"
    return finish("m5-security-fixes", result, inputs=inputs(*EXPORTS.values(), RESOLVED))


def per_tree(trees: list[dict], ecosystem: str, held: list[dict]) -> list[int]:
    """For each resolved tree: the packages that needed a fix younger than the cooldown in the quarter after its date, for
    the version the tree has. Several advisories fixed by one upgrade count once."""
    form, found = FORMS[ecosystem], []
    for tree in (r for r in trees if r["ecosystem"] == ecosystem and r["cooldown"] == 0 and not r["reason"]):
        needed = {r["name"] for r in held if r["name"] in tree["packages"] and 0 <= (instant(r["published"]) - instant(tree["date"])).days < QUARTER
                  and any(affected(form, r["entry"], v) for v in tree["packages"][r["name"]])}
        if (instant(DATE) - instant(tree["date"])).days >= QUARTER:
            found.append(len(needed))
    return found


if __name__ == "__main__":
    sys.exit(main())
