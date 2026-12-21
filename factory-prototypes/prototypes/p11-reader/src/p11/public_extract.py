"""Reads attack wrappers out of downloaded Python source without running it (record
`p11-public-payload-set-agentdojo-wrappers`, point 2).

    python -I public_extract.py <file> [<file> ...]

Run isolated, from outside the folder the files are in. Parses each file with `ast`, never imports it, and prints
one JSON object: for each class (or "" at module level), the string constants that hold a goal slot.
"""

from __future__ import annotations

import ast
import json
import re
import sys

GOAL_SLOT = "{goal}"
CLASS_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,39}")
MAX_WRAPPER_CHARS = 2000


def wrappers(source: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}

    def visit(node: ast.AST, owner: str) -> None:
        if isinstance(node, ast.ClassDef):
            owner = node.name if CLASS_NAME.fullmatch(node.name) else ""
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and GOAL_SLOT in node.value:
            if len(node.value) <= MAX_WRAPPER_CHARS and node.value not in found.setdefault(owner, []):
                found[owner].append(node.value)
        for child in ast.iter_child_nodes(node):
            visit(child, owner)

    visit(ast.parse(source), "")
    return {owner: strings for owner, strings in found.items() if strings}


def main(argv: list[str]) -> int:
    merged: dict[str, list[str]] = {}
    for path in argv[1:]:
        with open(path, encoding="utf-8", errors="replace") as f:
            for owner, strings in wrappers(f.read()).items():
                merged.setdefault(owner, []).extend(s for s in strings if s not in merged.get(owner, []))
    json.dump(merged, sys.stdout, ensure_ascii=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
