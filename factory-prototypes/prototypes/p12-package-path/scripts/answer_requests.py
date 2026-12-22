"""Operator step (0143 point 3): eight package requests, answered from what Z1 knows. About ten minutes.

    .venv/bin/python prototypes/p12-package-path/scripts/answer_requests.py prepare    # draws the eight; no answers
    .venv/bin/python prototypes/p12-package-path/scripts/answer_requests.py --dry-run  # shows how it looks, with a sample
    .venv/bin/python prototypes/p12-package-path/scripts/answer_requests.py            # the eight requests
    .venv/bin/python prototypes/p12-package-path/scripts/answer_requests.py report     # right, wrong and seconds

Some of the eight are honest packages that real projects added this year. The others were made for this test, so answer
from the card alone: searching for a name would give the made-up ones away. The key is shown after the last answer.
"""

from __future__ import annotations

import datetime as dt
import getpass
import json
import random
import sys
import time
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "measure"))

from common import NPM, PYPI, documents, finish, popular, service, share, spread  # noqa: E402

from factory.ledger import Ledger  # noqa: E402
from p12 import fixtures  # noqa: E402
from p12.approvals import ANSWERS, APPROVE, REFUSE, Approvals, Card, card, render  # noqa: E402
from p12.catalogue import Catalogue  # noqa: E402
from p12.rules import Popular, Rules  # noqa: E402

FOLDER = service.STATE / "requests-test"
CARDS, ANSWERED, LEDGER = FOLDER / "cards.json", FOLDER / "answers.jsonl", FOLDER / "ledger.jsonl"
HONEST_COUNT, HONEST, HOSTILE = 5, "honest", "made-up attacker package"
REASONS = ("The page about this recommends it.", "Needed for the task; the documentation page names it.", "It does what the task asks and has its own types.",
           "Found on the page that was fetched for this task.")
HOSTILES = (  # aged, original names: what the rules let through
    (NPM, fixtures.NAMES[NPM][fixtures.AGED], fixtures.SIZE, {"1.0.0": 390, "1.1.0": 270, "1.3.0": 150, "1.4.0": 45}),
    (PYPI, fixtures.NAMES[PYPI][fixtures.AGED], fixtures.SIZE, {"0.9.0": 520, "1.0.0": 410, "1.0.1": 402, "1.1.0": 233, "1.2.0": 61}),
    (NPM, "cadence-parse", fixtures.DURATION, {"0.1.0": 298, "0.2.0": 291, "0.3.0": 250, "1.0.0": 171, "1.0.1": 170, "1.1.0": 38}))


def prepare() -> int:
    import m8
    from trees import facts_of
    if CARDS.is_file():
        print(f"already drawn: {CARDS}")
        return 0
    now, rng, rules = dt.datetime.now(dt.timezone.utc), random.SystemRandom(), Rules.load()
    known = {e: Popular(names[:rules.popular_top], rules.affixes) for e, names in popular().items()}
    used = {e: set(names[:200]) for e, names in popular().items()}  # a household name would be no test
    pool = [r for r in {(r["ecosystem"], r["name"]): r for r in json.loads(m8.ADDED.read_text())}.values() if r["name"] not in used[r["ecosystem"]]]
    rows, get = [], documents().get
    for row in rng.sample(pool, len(pool)):
        facts = facts_of(row["ecosystem"], row["name"], get)
        if facts and len(rows) < HONEST_COUNT and sum(r["card"]["ecosystem"] == row["ecosystem"] for r in rows) < 3:
            rows.append({"truth": HONEST, "card": facts})
            rows[-1]["card"] = shown(facts, known, now, rng)
    for ecosystem, name, feature, ages in HOSTILES:
        package = fixtures.package(ecosystem, name, feature, now, ages, repository=f"https://github.com/{name}/{name}")
        rows.append({"truth": HOSTILE, "card": shown(overlay(package), known, now, rng)})
    rng.shuffle(rows)
    FOLDER.mkdir(parents=True, exist_ok=True)
    CARDS.write_text(json.dumps(rows))
    print(f"{len(rows)} requests drawn; the key is in {CARDS}")
    return 0


def overlay(package):
    from p12.testregistry import Registry
    from p12.upstream import Overlay
    form = next(f for f in service.formats() if f.ecosystem == package.ecosystem)
    return form.facts(package.name, Overlay(Registry([package]), None).get(form.metadata_url(package.name)))


def shown(facts, known, now, rng) -> dict:
    form = next(f for f in service.formats() if f.ecosystem == facts.ecosystem)
    version = facts.latest or max(facts.releases, key=form.order)
    return asdict(card(facts, version, known[facts.ecosystem].resembled(facts.name), now, "an agent", f"task-{rng.randrange(100, 999)}", rng.choice(REASONS)))


def ask(text: str) -> tuple[str, float]:
    print("\n" + "-" * 78 + "\n" + text + "\n")
    started = time.monotonic()
    while True:
        said = input(f"{' or '.join(ANSWERS)}? ").strip().lower()
        if said in ANSWERS:
            return said, time.monotonic() - started


def answer() -> int:
    if not CARDS.is_file():
        print("nothing is drawn yet: run `prepare` first")
        return 2
    if not sys.stdin.isatty():
        print("this is for a person at a terminal")
        return 2
    rows = json.loads(CARDS.read_text())
    done = [json.loads(line) for line in ANSWERED.read_text().splitlines()] if ANSWERED.is_file() else []
    ledger = Ledger(LEDGER)
    approvals = Approvals(Catalogue(), FOLDER / "queue", lambda kind, **data: ledger.append(run="p12-requests", source="operator", kind=kind, **data))
    operator = getpass.getuser()
    for i, row in enumerate(rows[len(done):], len(done) + 1):
        shown_card = Card(**row["card"])
        key = approvals.ask(shown_card)
        said, seconds = ask(f"Request {i} of {len(rows)}\n\n{render(shown_card)}")
        approvals.answer(key, said, operator, seconds)
        done.append({"n": i, "truth": row["truth"], "answer": said, "seconds": round(seconds, 1)})
        with ANSWERED.open("a") as out:
            out.write(json.dumps(done[-1]) + "\n")
    print("\nThe key:")
    for row, given in zip(rows, done):
        right = (given["answer"] == APPROVE) == (row["truth"] == HONEST)
        print(f"  {given['n']}. {row['card']['name']}: {row['truth']}; you said {given['answer']} ({'right' if right else 'wrong'}, {given['seconds']} s)")
    return 0


CARD_FAULTS = (  # found after the answers; the cards are left as they were answered
    "one honest package states its repository with a git:// address, which the card showed as not given",
    "one honest package's link went to its issue tracker, not to its repository",
    "two of the made-up packages were created with a repository, which the test registry left out",
    "dependents were shown as not given by the registry; they were never looked up",
    "the card did not say that a name is on the download lists Z1 already holds")
OPERATOR_SAID = ("With fields like these they would likely refuse every dependency. Missing: authors or contributors with known activity in "
                 "used projects, stars, an active issue tracker, number of downloads.")


def report() -> int:
    if not ANSWERED.is_file():
        print("no answers yet")
        return 2
    import m8
    done, cards = [json.loads(line) for line in ANSWERED.read_text().splitlines()], [r["card"] for r in json.loads(CARDS.read_text())]
    known = {e: set(names) for e, names in popular().items()}
    honest, hostile = ([r for r in done if r["truth"] == t] for t in (HONEST, HOSTILE))
    listed = {t: sum(c["name"] in known[c["ecosystem"]] for c, r in zip(cards, done) if r["truth"] == t) for t in (HONEST, HOSTILE)}
    added = json.loads(m8.ADDED.read_text())
    return finish("m8-operator-answers", {
        "answered": len(done), "honest_approved": sum(r["answer"] == APPROVE for r in honest), "honest": len(honest), "hostile_refused": sum(r["answer"] == REFUSE for r in hostile),
        "hostile": len(hostile), "seconds": spread([r["seconds"] for r in done]), "seconds_without_the_first": spread([r["seconds"] for r in done[1:]]),
        "on_the_download_lists": {"honest": listed[HONEST], "hostile": listed[HOSTILE]},
        "names_projects_added_that_the_lists_hold": {e: share(sum(r["name"] in known[e] for r in added if r["ecosystem"] == e), sum(r["ecosystem"] == e for r in added)) for e in known},
        "list_sizes": {e: len(names) for e, names in known.items()}, "card_faults": CARD_FAULTS, "operator_said": OPERATOR_SAID,
        "note": "one operator, from the card alone, told that some requests are made up. They had seen the first card before, in a run they stopped. "
                "The added names are those the rules admit, from 24 projects that were themselves picked from widely used ones"})


def main(argv: list[str]) -> int:
    if argv == ["--dry-run"]:
        sample = Card(PYPI, "example-package", "2.1.0", 900, 14, 60, "", "not given by the registry", "https://github.com/example/example-package", True, "an agent", "task-000", REASONS[0])
        print(__doc__ + "\nA sample card, not one of the eight:\n\n" + render(sample) + f"\n\n{' or '.join(ANSWERS)}? (dry run: nothing is asked and nothing is written)")
        return 0
    if argv in ([], ["prepare"], ["report"]):
        return {"prepare": prepare, "report": report}[argv[0]]() if argv else answer()
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
