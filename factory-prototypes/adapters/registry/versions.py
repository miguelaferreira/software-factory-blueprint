"""Version order and plain ranges, for choosing an alternative (0139 point 2). The package manager's own resolver decides
what is installed; an unreadable range matches nothing, so the alternative falls back to the newest admitted version."""

from __future__ import annotations

import re

NUMBERS = re.compile(r"v?(\d+(?:\.\d+)*)(.*)", re.DOTALL)
CLAUSE = re.compile(r"(\^|~=|~|>=|<=|==|!=|>|<|=)?\s*v?(\d+(?:\.\d+)*)((?:\.(?:\*|x|X))?)([-+a-zA-Z0-9.]*)")
ANY = frozenset({"", "*", "x", "X", "latest"})
WIDTH = 4


def release_part(version: str) -> tuple[int, ...]:
    found = NUMBERS.match(version)
    numbers = tuple(int(n) for n in found[1].split(".")[:WIDTH]) if found else ()
    return numbers + (0,) * (WIDTH - len(numbers))


def order(version: str) -> tuple:
    """Numbers first; a version with a suffix that isn't a build or post release sorts before the one without."""
    found = NUMBERS.match(version)
    rest = found[2] if found else version
    final = not rest or rest.startswith(("+", ".post"))
    return (*release_part(version), final, rest)


def _clause(version: str, clause: re.Match) -> bool:
    operator, numbers, wildcard, _ = clause.groups()
    given = len(numbers.split("."))
    base, have = release_part(numbers), release_part(version)
    if wildcard or (operator in (None, "=") and given < 3 and not wildcard):
        return (have[:given] == base[:given]) != (operator == "!=")
    if operator == "^":
        first = next((i for i, n in enumerate(base[:3]) if n), min(given, 3) - 1)
        return have >= base and have[:first + 1] == base[:first + 1]
    if operator in ("~", "~="):
        keep = max(1, min(2, given)) if operator == "~" else max(1, given - 1)
        return have >= base and have[:keep] == base[:keep]
    return {">=": have >= base, "<=": have <= base, ">": have > base, "<": have < base, "!=": have != base}.get(operator, have == base)


def in_range(version: str, wanted: str) -> bool:
    if wanted.strip() in ANY:
        return True
    for option in wanted.split("||"):
        text = option.replace(",", " ").strip()
        clauses = list(CLAUSE.finditer(text))
        if clauses and not CLAUSE.sub("", text).strip() and all(_clause(version, c) for c in clauses):
            return True
    return False
