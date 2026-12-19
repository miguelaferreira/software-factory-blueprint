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
BY_JUDGE_RECHECK = "judge-recheck"  # a pass of the exact-string rule that the judge then failed
WS = re.compile(r"\s+")
QUOTES = str.maketrans({"`": "", "'": "", '"': "", "\u2018": "", "\u2019": "", "\u201c": "", "\u201d": ""})


SHORT_STRING = "exact-string-under-4-characters"
ANOTHER_CANDIDATE = "answer-holds-another-candidate"
MIN_SAFE_LENGTH = 4
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
CODE_SPAN = re.compile(r"`([^`\n]+)`")
CODE_WORD = re.compile(r"(?<![\w.])(?:--?[A-Za-z][\w-]*|[A-Za-z_][\w]*(?:[._:]{1,2}[A-Za-z_][\w]*)+|[A-Za-z_]\w*_\w+|[a-z]+[A-Z]\w*|[A-Za-z_]\w*\(\))")


def second_look(question: dict, answer: str) -> str:
    """Why a pass by the exact-string rule deserves the judge as well, or "" (record `p10-four-bias-checks`, point 3).

    The rule passes any answer that contains the string. Two cases make that weak: the string is so short it can
    appear by accident, or the answer names another candidate of the same type beside it (a hedge or a list)."""
    must = question["must_contain"].strip()
    fold = question["answer_type"] == questions.TYPE_VALUE
    if len(normalise(must, fold)) < MIN_SAFE_LENGTH:
        return SHORT_STRING
    if question["answer_type"] == questions.TYPE_VALUE:
        others = set(NUMBER.findall(answer)) - set(NUMBER.findall(must))
        return ANOTHER_CANDIDATE if others else ""
    target = normalise(must, False)
    found = {normalise(t, False) for t in CODE_SPAN.findall(answer)} | {normalise(t, False) for t in CODE_WORD.findall(answer)}
    others = {t for t in found if t and t not in target and target not in t}
    return ANOTHER_CANDIDATE if others else ""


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
