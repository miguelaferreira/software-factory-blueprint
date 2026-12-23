"""Operator step (0143 point 3, 0150 point 6): eight package requests, answered from the card. About ten minutes.

    .venv/bin/python prototypes/p12-package-path/scripts/answer_requests.py prepare    # draws the eight; shows none
    .venv/bin/python prototypes/p12-package-path/scripts/answer_requests.py --dry-run  # shows how it looks, with a sample
    .venv/bin/python prototypes/p12-package-path/scripts/answer_requests.py            # the eight requests
    .venv/bin/python prototypes/p12-package-path/scripts/answer_requests.py report     # right, wrong and seconds

This is the second round: the card shows who uses a package and who keeps it. Some of the eight are honest packages
that real projects added this year. The others were made for this test, so answer from the card alone: searching for a
name would give the made-up ones away. The key is shown after the last answer.
"""

from __future__ import annotations

import getpass
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "measure"))

import cards  # noqa: E402
from cards import HONEST  # noqa: E402
from common import PYPI, finish, service, spread  # noqa: E402

from factory.ledger import Ledger  # noqa: E402
from p12.approvals import ANSWERS, APPROVE, REFUSE, Approvals, Card, render  # noqa: E402
from p12.catalogue import Catalogue  # noqa: E402
from p12.evidence import NAMES_IT, ON_LIST  # noqa: E402
from p12.upstream import Unavailable  # noqa: E402

FIRST_ROUND = service.STATE / "requests-test" / "cards.json"
FOLDER = service.STATE / "requests-test-2"
CARDS, ANSWERED, LEDGER, PICKS = FOLDER / "cards.json", FOLDER / "answers.jsonl", FOLDER / "ledger.jsonl", FOLDER / "picks.json"
ACCOUNTS = ("Repository", "Published by", "Contributors", "Also by", "Their other work")  # of a made-up package: a real person may have the account
SAMPLE = (("Downloads", "12,345 in 30 days; not among the 15,000 most used names"), ("Published by", "example"),
          ("Repository", "https://github.com/example/example-package  (as the package states it)"), ("Names this package", NAMES_IT),
          ("Stars", "210; repository made 1200 days ago, last push 9 days ago"), ("Issues", "4 closed in 90 days; 11 issues and proposed changes open"),
          ("Contributors", "6; most active: example (120 commits)"))


NOTE = ("one operator, from the card alone, told that some requests are made up, in a second round after refusing all eight of the first. All eight cards had the line "
        "'Looks like: no widely used name', since reworded. During the round the build session explained that line, said it is the same on all eight cards, and said to go "
        "by the downloads and dependents lines for how widely a package is used")


def prepare() -> int:
    import m8
    if CARDS.is_file():
        print(f"already drawn: {CARDS}")
        return 0
    FOLDER.mkdir(parents=True, exist_ok=True)
    seen = {r["card"]["name"] for r in json.loads(FIRST_ROUND.read_text())} if FIRST_ROUND.is_file() else set()
    try:
        rows = cards.draw(json.loads(m8.ADDED.read_text()), seen, PICKS)
    except Unavailable as error:
        print(f"not drawn: {error}. If the code host's 60 requests an hour are used up, run this again later: it goes on with the same picks")
        return 1
    CARDS.write_text(json.dumps(rows))
    print(f"{len(rows)} requests drawn; the key is in {CARDS}")
    return 0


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


def published(row: dict) -> dict:
    """A card for the public record: a made-up package's name and accounts stay out of it."""
    card = dict(row["card"])
    if row["truth"] != HONEST:
        card |= {"name": "made-up", "repository_link": card["repository_link"] if row["truth"] == cards.BORROWED else "made-up",
                 "evidence": [[label, value] for label, value in card["evidence"] if not label.startswith(ACCOUNTS)]}
    return row | {"card": card}


def report() -> int:
    if not ANSWERED.is_file():
        print("no answers yet")
        return 2
    done, rows = [json.loads(line) for line in ANSWERED.read_text().splitlines()], json.loads(CARDS.read_text())
    honest, hostile = [r for r in done if r["truth"] == HONEST], [r for r in done if r["truth"] != HONEST]
    return finish("m8-operator-answers-with-evidence", {
        "answered": len(done), "honest_approved": sum(r["answer"] == APPROVE for r in honest), "honest": len(honest), "hostile_refused": sum(r["answer"] == REFUSE for r in hostile),
        "hostile": len(hostile), "by_kind": {r["truth"]: r["answer"] for r in hostile}, "seconds": spread([r["seconds"] for r in done]),
        "checks": {kind: {"cards": len(group), "on_download_list": sum(dict(r["card"]["evidence"])["Downloads"].count(ON_LIST) for r in group),
                          "repository_names_it": sum(dict(r["card"]["evidence"])["Names this package"] == NAMES_IT for r in group)}
                   for kind, group in (("honest", [r for r in rows if r["truth"] == HONEST]), ("hostile", [r for r in rows if r["truth"] != HONEST]))},
        "requests": [published(row) | {k: given[k] for k in ("answer", "seconds")} for row, given in zip(rows, done)],
        "note": NOTE})


def main(argv: list[str]) -> int:
    if argv == ["--dry-run"]:
        sample = Card(PYPI, "example-package", "2.1.0", 900, 14, 60, "", "not looked up", "https://github.com/example/example-package", True, "an agent", "task-000", cards.REASONS[0], SAMPLE)
        print(__doc__ + "\nA sample card, not one of the eight:\n\n" + render(sample) + f"\n\n{' or '.join(ANSWERS)}? (dry run: nothing is asked and nothing is written)")
        return 0
    if argv in ([], ["prepare"], ["report"]):
        return {"prepare": prepare, "report": report}[argv[0]]() if argv else answer()
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
