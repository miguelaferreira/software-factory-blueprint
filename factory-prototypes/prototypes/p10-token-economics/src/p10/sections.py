"""Section matching for versioned-docs delivery (R2; record `p10-sections-by-bm25-under-a-ceiling`).

Inert text is split at headings; sections are ranked against the question and topic with BM25; the best are delivered
in document order under a token ceiling. Deterministic, no model.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

K1 = 1.2
B = 0.75
HEADING_WEIGHT = 2
CEILING_TOKENS = 2000
SWEEP_CEILINGS = (1000, 2000, 4000)
TRUNCATED = "[section truncated]"
NO_MATCH = "[no matching section]"
HEADING = re.compile(r"^(#{1,6}) +(.+?)\s*$")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
WORD = re.compile(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*")
CASE_BREAK = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
DEFAULT_CHARS_PER_TOKEN = 3.5


@dataclass(frozen=True)
class Section:
    index: int
    path: tuple[str, ...]  # the chain of enclosing headings, outermost first
    body: str

    def rendered(self) -> str:
        head = " > ".join(self.path)
        return f"[{head}]\n{self.body}".strip() if head else self.body.strip()


def split(text: str) -> list[Section]:
    """Sections at Markdown heading lines outside code fences. Text before the first heading has an empty path."""
    sections: list[Section] = []
    stack: list[tuple[int, str]] = []
    lines: list[str] = []
    path: tuple[str, ...] = ()
    fence = ""

    def close():
        body = "\n".join(lines).strip()
        if body or path:
            sections.append(Section(len(sections), path, body))
        lines.clear()

    for line in text.split("\n"):
        mark = FENCE.match(line)
        if mark and not fence:
            fence = mark.group(1)[0] * 3
        elif mark and fence and mark.group(1).startswith(fence):
            fence = ""
        heading = None if fence else HEADING.match(line)
        if heading:
            close()
            level = len(heading.group(1))
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, heading.group(2)))
            path = tuple(title for _, title in stack)
        else:
            lines.append(line)
    close()
    return sections


def tokens(text: str) -> list[str]:
    """Lower-cased words; an identifier is indexed whole and also split at dots, underscores and case changes."""
    out: list[str] = []
    for word in WORD.findall(text):
        out.append(word.lower())
        parts = [p for chunk in re.split(r"[._]", word) for p in CASE_BREAK.split(chunk) if p]
        if len(parts) > 1:
            out.extend(p.lower() for p in parts)
    return out


def rank(sections: list[Section], query: str) -> list[float]:
    """BM25 score of each section for the query. The heading path counts twice."""
    documents = [tokens(" ".join(s.path)) * HEADING_WEIGHT + tokens(s.body) for s in sections]
    count = len(documents)
    average = sum(len(d) for d in documents) / count if count else 0.0
    frequency: dict[str, int] = {}
    for document in documents:
        for term in set(document):
            frequency[term] = frequency.get(term, 0) + 1
    terms = set(tokens(query))
    scores = []
    for document in documents:
        counts: dict[str, int] = {}
        for term in document:
            if term in terms:
                counts[term] = counts.get(term, 0) + 1
        score = 0.0
        for term, tf in counts.items():
            idf = math.log(1 + (count - frequency[term] + 0.5) / (frequency[term] + 0.5))
            score += idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * len(document) / (average or 1)))
        scores.append(score)
    return scores


def _cut(text: str, limit_chars: int) -> str:
    """Cut at the last paragraph boundary under the limit that leaves any open code fence closed."""
    if len(text) <= limit_chars:
        return text
    head = text[:limit_chars]
    at = head.rfind("\n\n")
    head = head[:at] if at > 0 else head
    if len(re.findall(r"^\s*```", head, flags=re.M)) % 2:
        head += "\n```"
    return head.rstrip() + "\n" + TRUNCATED


@dataclass(frozen=True)
class Delivery:
    text: str
    chosen: tuple[int, ...]
    truncated: bool
    sections: int
    top_by_heading_agrees: bool


def select(text: str, query: str, ceiling_tokens: int = CEILING_TOKENS,
           chars_per_token: float = DEFAULT_CHARS_PER_TOKEN) -> Delivery:
    """The delivery for one request: best sections under the ceiling, in document order."""
    sections = split(text)
    if not sections:
        return Delivery(NO_MATCH, (), False, 0, False)
    scores = rank(sections, query)
    order = sorted(range(len(sections)), key=lambda i: (-scores[i], i))
    budget = int(ceiling_tokens * chars_per_token)
    chosen: list[int] = []
    rendered: dict[int, str] = {}
    used = 0
    truncated = False
    for i in order:
        if scores[i] <= 0:
            break
        piece = sections[i].rendered()
        if used + len(piece) > budget:
            if not chosen:  # the best section alone is over the ceiling: deliver its head
                rendered[i] = _cut(piece, budget)
                chosen.append(i)
                truncated = True
            break
        rendered[i] = piece
        chosen.append(i)
        used += len(piece) + 2
    if not chosen:
        return Delivery(NO_MATCH, (), False, len(sections), False)
    heading_scores = rank([Section(s.index, s.path, "") for s in sections], query)
    by_heading = max(range(len(sections)), key=lambda i: (heading_scores[i], -i))
    body = "\n\n".join(rendered[i] for i in sorted(chosen))
    return Delivery(body, tuple(sorted(chosen)), truncated, len(sections),
                    heading_scores[by_heading] > 0 and by_heading == order[0])
