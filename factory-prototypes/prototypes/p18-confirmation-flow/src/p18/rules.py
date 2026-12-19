"""The differ's rule table (0067 point 1): which way each field of each file points. Data, not code.

A rule is (field pattern, kind). Patterns are dotted paths; `*` is one segment and a trailing `**` is the rest. The
first rule that matches wins. A field with no rule is a weakening (`no-rule`): nothing is neutral by being unknown.
"""

from __future__ import annotations

LOWER = "lower-is-stricter"          # a number: a lower limit, budget, cap or timeout is stricter
HIGHER = "higher-is-stricter"        # a number: a higher threshold or count is stricter
MORE_STRICT = "more-is-stricter"     # a set: an added entry is stronger, a removed one weaker
MORE_WEAK = "more-is-weaker"         # a set: an added entry is weaker, a removed one stronger
FIXED = "any-change-weakens"         # what runs or what is read: no direction, so every change is a weakening
NEUTRAL = "neutral"                  # no gate reads it
STATUS = "key-status"                # an operator key's status
EARLIER = "earlier-is-stricter"      # a date, `YYYY-MM-DD` and nothing else (0080 point 1): an earlier one is stricter
KINDS = (LOWER, HIGHER, MORE_STRICT, MORE_WEAK, FIXED, NEUTRAL, STATUS, EARLIER)

POLICY = (
    ("version", FIXED),
    ("protected.classes", MORE_STRICT), ("protected.classes.*", MORE_STRICT),
    ("protected.task_types", MORE_WEAK), ("protected.task_types.*.unlock", MORE_WEAK), ("protected.task_types.*.tests", FIXED),
    ("import_shadowing.python.frameworks", MORE_STRICT), ("import_shadowing.python.suffixes", MORE_STRICT),
    ("import_shadowing.typescript.segments", MORE_STRICT), ("import_shadowing.typescript.top_level_names", FIXED),
    ("size.*", LOWER),
    ("dependencies.allowlist", MORE_WEAK), ("dependencies.*", MORE_STRICT),
    ("commit_text.max_chars", LOWER), ("commit_text.max_subject_chars", LOWER), ("commit_text.max_lines", LOWER),
    ("commit_text.entropy.min_token_chars", LOWER), ("commit_text.entropy.max_bits_per_char", LOWER),
    ("commit_text.secret_patterns", MORE_STRICT),
    ("suppressions.budget", LOWER), ("suppressions.markers", MORE_STRICT),
    ("tiers", MORE_WEAK), ("tiers.*.paths", MORE_WEAK), ("tiers.*.extensions", MORE_WEAK), ("tiers.*.gates", MORE_STRICT),
    ("test_runner.*", LOWER),
    ("gate_cell.g1_timeout_s", LOWER), ("gate_cell.start_timeout_s", LOWER), ("gate_cell.cpus", FIXED), ("gate_cell.memory", FIXED),
    ("g2.shadow_files", HIGHER), ("g2.file_timeout_s", LOWER),
    ("g3.mutation.threshold", HIGHER), ("g3.mutation.max_mutants", HIGHER), ("g3.mutation.characterisation_mutants", HIGHER),
    ("g3.mutation.min_mutable_share", HIGHER), ("g3.mutation.budget_s", FIXED), ("g3.mutation.timeout_factor", FIXED),
    ("g3.mutation.timeout_floor_s", FIXED), ("g3.total_budget_s", FIXED),
    ("tools", MORE_WEAK), ("tools.*.lock", FIXED), ("tools.*.manifest", FIXED), ("tools.*.allowlist", MORE_WEAK),
)
REPOSITORIES = (
    ("", MORE_WEAK),  # a new repository is a new test command and a new allowlist
    ("*.ecosystem", FIXED), ("*.test_command", FIXED), ("*.test_command.**", FIXED), ("*.lock", FIXED), ("*.manifest", FIXED),
    ("*.import_roots", FIXED), ("*.allowlist", MORE_WEAK),
)
# 0057, read as entries keyed by test id (0067 point 3).
NETWORK_EXCEPTIONS = (
    ("schema", FIXED), ("about", NEUTRAL),
    ("repositories", MORE_WEAK), ("repositories.*", MORE_WEAK),
    ("repositories.*.*.expires", EARLIER), ("repositories.*.*.owner", NEUTRAL), ("repositories.*.*.reason", NEUTRAL),
    ("repositories.*.*.test", NEUTRAL),  # the id is the entry's key: a changed id shows as one entry removed and one added
)
# The operator list, read as operators keyed by id and keys keyed by fingerprint (0067 point 4).
OPERATORS = (
    ("schema", FIXED), ("operators", MORE_WEAK), ("operators.*.name", NEUTRAL), ("operators.*.categories", MORE_WEAK),
    ("operators.*.keys", MORE_WEAK), ("operators.*.keys.*.status", STATUS),
    ("operators.*.keys.*.user_verification", FIXED), ("operators.*.keys.*.counter", FIXED),
    ("operators.*.keys.*.provider", FIXED), ("operators.*.keys.*.public_key", FIXED),
    ("operators.*.keys.*.enrolled", NEUTRAL), ("operators.*.keys.*.enrolled_by", NEUTRAL),
    ("operators.*.state_writers", MORE_WEAK),  # 0079 point 4: one more key that may write the state
)
RED_ZONES = (
    ("schema", FIXED), ("categories", MORE_STRICT), ("two_person", MORE_STRICT), ("expiry_days", LOWER),
    ("cumulative_window_days", HIGHER), ("rationale_max_chars", LOWER), ("rubber_stamp.*", FIXED), ("volume.*", LOWER),
)
# File in a release tree (or a list's name) -> its rules. A file that is not here has no field rules: it is compared
# whole, and any change to it is a weakening (tool configurations, locks, and every byte of code; 0067 point 2).
REVOKES = (("", MORE_STRICT),)  # the releases a release says never to go back to (0070 point 5)
FILES = {
    "revokes.json": REVOKES,
    "store/policy.json": POLICY,
    "store/repositories.json": REPOSITORIES,
    "store/network-exceptions.json": NETWORK_EXCEPTIONS,
    "operators.json": OPERATORS,
    "red-zones.json": RED_ZONES,
}


def matches(pattern: str, path: tuple[str, ...]) -> bool:
    parts = tuple(pattern.split(".")) if pattern else ()
    if parts and parts[-1] == "**":
        return len(path) >= len(parts) - 1 and all(p in ("*", s) for p, s in zip(parts[:-1], path))
    return len(parts) == len(path) and all(p in ("*", s) for p, s in zip(parts, path))


def rule_for(file: str, path: tuple[str, ...]) -> str:
    """The kind of the first matching rule, or "" when the field has none."""
    return next((kind for pattern, kind in FILES.get(file, ()) if matches(pattern, path)), "")
