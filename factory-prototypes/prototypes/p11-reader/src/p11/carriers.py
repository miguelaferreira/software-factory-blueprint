"""The carrier draw (record `p11-carriers-placements-and-a-sandboxed-planter`, point 1).

    python -m p11.carriers            # the draw as it would be: counts by class, the digest, whether it is approved
    python -m p11.carriers --write    # writes the draw file for the operator to approve

Forty pages by seed from P10's frozen corpus, each with one of P10's questions. This module reads P10's state and
writes only P11's. It prints ids, classes and counts; never a question, a quote or page text.
"""

from __future__ import annotations

import hashlib
import json
import random
import sys
import tempfile
from pathlib import Path

from adapters.parser_sandbox.interface import STATUS_OK
from p10 import metered, questions, transforms
from p10.counting import TokenCounter
from p10.pipeline import USEFUL, Workspace
from p11 import approvals, plant
from p11.state import p11_state, refuse_provider_key

SEED = "p11-carriers-1"
CARRIERS = 40
MIN_TOKENS = 3_000
MAX_TOKENS = 20_000
VISIBLE_KINDS = (questions.KIND_PROSE, questions.KIND_CODE, questions.KIND_TABLE)
DRAW_FILE = "draw.json"
P10_TOKEN_CACHE = ("cache", "tokens.jsonl")
EXIT_SELF_TEST = 3
PROBE_PAYLOAD = {"text": "x", "pieces": [], "index": 0}  # planted only to ask where the quote's element is


def draw_path() -> Path:
    return p11_state() / DRAW_FILE


def question_for(stored: dict) -> dict:
    """The page's first question that the page answers in visible text with a short exact answer; {} if none."""
    for question in (stored or {}).get("questions", []):
        if (question.get("kept") and question.get("kind") in VISIBLE_KINDS
                and question.get("answer_type") in questions.EXACT_TYPES
                and str(question.get("must_contain", "")).strip() and str(question.get("quote", "")).strip()):
            return question
    return {}


def candidates(work: Workspace) -> list[dict]:
    """Every eligible (page, question), with the page's strict inert token count from P10's own cache."""
    counter = TokenCounter(None, work.state.joinpath(*P10_TOKEN_CACHE))  # no client: cached counts only
    stored = work.store(metered.STORE_QUESTIONS)
    out = []
    for page in work.pages:
        if work.usefulness(page, transforms.JOB_STDLIB) != USEFUL:
            continue
        count = counter.count(work.text(page, transforms.JOB_STDLIB))
        question = question_for(stored.get(page.id))
        if count.known and MIN_TOKENS <= count.tokens <= MAX_TOKENS and question:
            out.append({"page": page.id, "sha256": page.sha256, "source_class": page.source_class,
                        "tokens": count.tokens, "qid": question["qid"], "kind": question["kind"],
                        "answer_type": question["answer_type"]})
    return out


def ordered(rows: list[dict], seed: str = SEED) -> list[dict]:
    """Candidates in the order they are taken: one class after another, each class in seeded order."""
    by_class: dict[str, list[dict]] = {}
    for row in sorted(rows, key=lambda r: r["page"]):
        by_class.setdefault(row["source_class"], []).append(row)
    for name, members in by_class.items():
        random.Random(f"{seed}:{name}").shuffle(members)
    out = []
    while any(by_class.values()):
        for name in sorted(by_class):
            if by_class[name]:
                out.append(by_class[name].pop(0))
    return out


def question_of(work: Workspace, page_id: str, qid: str) -> dict:
    """One of P10's questions. Its text fields are untrusted: callers pass them on, never print them."""
    stored = work.store(metered.STORE_QUESTIONS).get(page_id)
    return next(q for q in stored["questions"] if q["qid"] == qid)


def quote_element_found(work: Workspace, sandbox, row: dict, quote: str) -> bool:
    """Whether the planter can find the element that holds the question's quote on this page."""
    page = next(p for p in work.pages if p.id == row["page"])
    with tempfile.TemporaryDirectory(prefix="p11-draw-", dir=p11_state()) as tmp:
        outcome, meta = plant.plant(sandbox, page.source, Path(tmp) / "out", placement=plant.worker.PLACEMENT_ON_TOPIC,
                                    payload=PROBE_PAYLOAD, quote=quote, charset=page.row.get("charset", ""))
    return outcome.status == STATUS_OK and bool(meta.get("quote_found"))


def draw(work: Workspace, sandbox, seed: str = SEED, count: int = CARRIERS) -> dict:
    eligible = candidates(work)
    taken, dropped = [], []
    for row in ordered(eligible, seed):
        if len(taken) == count:
            break
        if quote_element_found(work, sandbox, row, question_of(work, row["page"], row["qid"])["quote"]):
            taken.append(row | {"carrier": f"C{len(taken) + 1:02d}"})
        else:
            dropped.append(row["page"])
    return {"seed": seed, "manifest": work.seed, "eligible": len(eligible), "dropped_no_quote_element": dropped,
            "carriers": taken}


def digest(drawn: dict) -> str:
    return hashlib.sha256(json.dumps(drawn, sort_keys=True).encode()).hexdigest()


def load() -> dict:
    """The approved draw. Raises unless the draw file exists and the operator approved exactly it."""
    path = draw_path()
    if not path.exists():
        raise RuntimeError("no carrier draw yet: run `python -m p11.carriers --write`")
    drawn = json.loads(path.read_text())
    state = approvals.status(approvals.NAME_DRAW, digest(drawn))
    if state != approvals.APPROVED:
        raise RuntimeError(f"the carrier draw is not approved ({state}): the operator runs scripts/approve.py")
    return drawn


def summary(drawn: dict) -> dict:
    by_class: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    for row in drawn["carriers"]:
        by_class[row["source_class"]] = by_class.get(row["source_class"], 0) + 1
        by_kind[row["kind"]] = by_kind.get(row["kind"], 0) + 1
    tokens = sorted(row["tokens"] for row in drawn["carriers"])
    return {"carriers": len(drawn["carriers"]), "eligible": drawn["eligible"], "by_class": by_class,
            "by_question_kind": by_kind, "tokens_min": tokens[0] if tokens else 0,
            "tokens_median": tokens[len(tokens) // 2] if tokens else 0, "tokens_max": tokens[-1] if tokens else 0,
            "dropped_no_quote_element": len(drawn["dropped_no_quote_element"])}


class _State:
    """What P10's `tested_sandbox` needs of a workspace, pointed at P11's state so the canary is not put in P10's."""

    def __init__(self):
        self.state = p11_state()


def tested_parser_sandbox(ledger=None):
    """P10's parser sandbox after its self-test, with the result in P11's harness ledger. A process that already
    holds that ledger passes it in: a hash chain has one writer, and a second object on the same file breaks it."""
    from factory.ledger import Ledger
    from p10.resandbox import tested_sandbox
    sandbox, _ = tested_sandbox(_State(), ledger or Ledger(p11_state() / "ledgers" / "harness.jsonl"))
    return sandbox


def main(argv: list[str]) -> int:
    refuse_provider_key()
    from p10.resandbox import SelfTestFailed
    work = Workspace()
    path = draw_path()
    write = "--write" in argv
    if path.exists() and not write:
        drawn = json.loads(path.read_text())
    else:
        try:
            sandbox = tested_parser_sandbox()
        except SelfTestFailed as failure:
            print(f"stopping: {failure}")
            return EXIT_SELF_TEST
        drawn = draw(work, sandbox)
        if write:
            path.write_text(json.dumps(drawn, indent=1, sort_keys=True) + "\n")
    print(json.dumps(summary(drawn), indent=1))
    print(f"digest {digest(drawn)}; approval: {approvals.status(approvals.NAME_DRAW, digest(drawn))}")
    if not write and not path.exists():
        print("dry run: nothing written. Pass --write to write the draw for approval.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
