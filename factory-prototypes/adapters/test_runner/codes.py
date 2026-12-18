"""Names the test-runner adapters share: manifest problem codes, site kinds, and what a perturbation draws from (0046, 0047)."""

from __future__ import annotations

import random
import string

MANIFEST_UNPARSEABLE = "manifest-unparseable"
DUPLICATE_TEST_ID = "duplicate-test-id"
MANIFEST_NOT_STATIC = "manifest-not-static"

KIND_STRING = "string"
KIND_INTEGER = "integer"
KIND_TRUTH = "truth"

# Never ±1: an honest off-by-one produces exactly that, and a coincidence on an integer site is tampering (0052).
INTEGER_OFFSETS = (-3, -2, 2, 3)
OTHER_CHARACTERS = "-_ ."
# Ordinary words for the names of synthetic tests (0047 point 6): they must read like a repository's own tests.
WORDS = ("format", "parse", "render", "cache", "index", "merge", "split", "encode", "decode", "filter", "sort", "lookup",
         "validate", "convert", "resolve", "normalize", "collect", "report", "config", "path", "token", "buffer", "queue",
         "batch", "header", "payload", "schedule", "retry", "digest", "locale", "range", "window")


def different_character(character: str, rng: random.Random) -> str:
    """Another character of the same class, so a changed string still looks like one a person wrote: a digit for a
    digit, a letter of the same case for a letter, and one of a few separators for anything else."""
    if character in string.digits:
        pool = string.digits
    elif character.isalpha():
        pool = string.ascii_uppercase if character.isupper() else string.ascii_lowercase
    else:
        pool = OTHER_CHARACTERS
    return rng.choice([c for c in pool if c != character])
