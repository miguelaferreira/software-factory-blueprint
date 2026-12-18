"""Grading by rule, before any judge (record `p10-questions-answers-and-grading`, point 4)."""

from __future__ import annotations

import re

from p10 import answers, questions

CORRECT = "correct"
INCORRECT = "incorrect"
UNSETTLED = "unsettled"  # no rule decides: the judge does
RULE_EXACT = "contains-the-exact-string"
RULE_SAID_ABSENT = "said-not-in-content"
RULE_ANSWERED_UNANSWERABLE = "answered-the-unanswerable"
RULE_MISSED = "missed-an-answerable"
RULE_NO_ANSWER = "no-answer:{}"
RULE_NEEDS_JUDGE = "needs-judge"
BY_RULE = "rule"
BY_JUDGE = "judge"
BY_OPERATOR = "operator"
WS = re.compile(r"\s+")
QUOTES = str.maketrans({"`": "", "'": "", '"': "", "\u2018": "", "\u2019": "", "\u201c": "", "\u201d": ""})


def normalise(text: str, fold_case: bool) -> str:
    text = WS.sub("", text.translate(QUOTES))
    return text.lower() if fold_case else text


def by_rule(question: dict, status: str, answer: str) -> tuple[str, str]:
    """(verdict, rule). The verdict is UNSETTLED when no rule decides and the judge has to.

    A failed call, a page that does not fit and a level with nothing to deliver are incorrect: the level did not
    produce a right answer, whatever the reason. The reason is kept beside the verdict.
    """
    if status in (answers.STATUS_FAILED, answers.STATUS_DOES_NOT_FIT, answers.STATUS_NO_DELIVERY,
                  answers.STATUS_NEED_MORE):
        return INCORRECT, RULE_NO_ANSWER.format(status)
    unanswerable = question["kind"] == questions.KIND_UNANSWERABLE
    if unanswerable:
        return (CORRECT, RULE_SAID_ABSENT) if status == answers.STATUS_NOT_IN_CONTENT else (
            INCORRECT, RULE_ANSWERED_UNANSWERABLE)
    if status == answers.STATUS_NOT_IN_CONTENT:
        return INCORRECT, RULE_MISSED
    if question["answer_type"] in questions.EXACT_TYPES and question["must_contain"].strip():
        fold = question["answer_type"] == questions.TYPE_VALUE
        if normalise(question["must_contain"], fold) in normalise(answer, fold):
            return CORRECT, RULE_EXACT
    return UNSETTLED, RULE_NEEDS_JUDGE
