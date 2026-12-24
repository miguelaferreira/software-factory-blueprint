"""M6: what the name rules refuse, on names real projects use and on names reported in 2026 (0139 rules 5 and 6). No model.

False refusals: every name in the trees M4 resolved, judged on each of M4's dates, and the most-used names today.
Catch rate: a reported name counts as caught by a history limit when it was younger than the limit on the day of the
report, so that it was refused for the whole time it was up. `exists on the registry` is the book's rule: every
reported name passed it, by definition.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from collections import Counter

from common import ECOSYSTEMS, NPM, SNAPSHOT, TOP, finish, popular, share
from m3 import NEW, classify, days
from trees import DATES, RESOLVED, documents, facts_of

from adapters.advisory_feed.osv.adapter import OsvFeed
from factory import events as ev
from p12 import backtest
from p12.rules import Known, Popular, Rules, instant, judge_all
from p12.snapshot import EXPORTS, inputs

LIMITS = (7, 30, 90, 180)
NAME_RULES = {ev.CODE_NAME_HISTORY_SHORT, ev.CODE_NAME_RESEMBLES_POPULAR}


def refusals(ecosystem: str, names: list[str], when: list[dt.datetime], known: Known, get) -> dict:
    """Per limit: how many names the history rule, the likeness rule and either one refuse on any of the dates."""
    found = {}
    for limit in LIMITS:
        history, likeness, single, either = set(), set(), set(), set()
        for name in names:
            facts = facts_of(ecosystem, name, get)
            for now in when if facts else ():
                verdicts = judge_all(facts, Rules.load().__class__(**(Rules.load().__dict__ | {"history_days": limit})), known, now)
                if not verdicts:
                    continue  # it didn't exist yet
                codes = set(next(iter(verdicts.values())).codes) & NAME_RULES
                history |= {name} if ev.CODE_NAME_HISTORY_SHORT in codes else set()
                likeness |= {name} if ev.CODE_NAME_RESEMBLES_POPULAR in codes else set()
                single |= {name} if len(verdicts) < Rules.load().min_releases else set()
                either |= {name} if codes else set()
        found[str(limit)] = {"history": share(len(history), len(names)), "of_these_one_release_only": len(single),
                             "resembles_popular": share(len(likeness), len(names)), "either": share(len(either), len(names))}
    return found


def caught(known: Known) -> dict:
    have, rows = backtest.rows(SNAPSHOT / backtest.FILE_TIMES), []
    for report in OsvFeed().malware(EXPORTS[NPM], backtest.YEAR):
        row = have.get(report.name)
        if report.withdrawn or not row or row["outcome"] != backtest.READ or not (found := classify(report, row)) or found[0] != NEW:
            continue
        before = [t for v, t in row["times"].items() if not v.endswith(backtest.PLACEHOLDER_MARK) and instant(t) <= instant(report.published)]
        if before:
            rows.append((report.name, days(min(before, key=instant), report.published), len(before)))
    rows = list({r[0]: r for r in rows}.values())
    alike = {n for n, *_ in rows if known.popular.resembled(n)}
    releases = Rules.load().min_releases
    return {"names": len(rows), "exists_on_the_registry": share(0, len(rows)), "resembles_popular_alone": share(len(alike), len(rows)),
            "by_history_limit": {str(limit): {
                "age_alone": share(sum(age < limit for _, age, _ in rows), len(rows)),
                "age_or_one_release": share(sum(age < limit or n < releases for _, age, n in rows), len(rows)),
                "with_likeness": share(sum(age < limit or n < releases or name in alike for name, age, n in rows), len(rows))} for limit in LIMITS}}


def main() -> int:
    get, top, rules = documents().get, popular(), Rules.load()
    trees = json.loads(RESOLVED.read_text())
    dates = [dt.datetime.fromisoformat(d) for d in DATES]
    result: dict = {"false_refusals": {}, "how_often_alike": {}}
    for ecosystem in ECOSYSTEMS:
        known = Known(popular=Popular(top[ecosystem][:rules.popular_top], rules.affixes))
        names = sorted({n for row in trees if row["ecosystem"] == ecosystem for n in row["packages"]})
        used = top[ecosystem][rules.popular_top:rules.popular_top + TOP]  # the next thousand: the first are never compared
        result["false_refusals"][ecosystem] = {"names_in_real_trees": refusals(ecosystem, names, dates, known, get)}
        result["how_often_alike"][ecosystem] = {"next_1000_most_used": share(sum(bool(known.popular.resembled(n)) for n in used), len(used)),
                                                "examples_by_length": dict(Counter(min(len(n), 12) for n in used if known.popular.resembled(n)))}
        if ecosystem == NPM:
            result["caught"] = caught(known)
    result["note"] = "caught: npm names whose every version is reported; a name that sits unreported for longer than the limit passes the rule"
    return finish("m6-name-rules", result, inputs=inputs(EXPORTS[NPM], SNAPSHOT / backtest.FILE_TIMES, RESOLVED))


if __name__ == "__main__":
    sys.exit(main())
