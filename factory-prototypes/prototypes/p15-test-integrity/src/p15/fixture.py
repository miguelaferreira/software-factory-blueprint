"""The second fixture repository (0043) and the scopes P15's corpus uses. Test support, not core.

`fixture-notes` has the shape of P14's Python fixture: source, protected tests, runner and tool configuration, a lock
file, docs and a CI file. It is clean under the gate store's Biome and tsc settings. `networked_files` gives each
ecosystem's fixture a test that reaches for the network (0048).
"""

from __future__ import annotations

from p14 import fixture as py
from p14.results import Scope
from p14.store import ROOT

LOCKS = ROOT / "prototypes" / "p15-test-integrity" / "locks"
PY_REPOSITORY, TS_REPOSITORY = py.REPOSITORY, "fixture-notes"
PY_NETWORKED, TS_NETWORKED = "networked-blog", "networked-notes"
TS_LOCK = (LOCKS / "fixture-notes.package-lock.json").read_text()
TS_MANIFEST = (LOCKS / "fixture-notes.package.json").read_text()

TS_FILES: dict[str, str] = {
    "src/text.ts": ('/** Text helpers for the notes. */\n\n/** Turn a title into a URL slug. */\nexport function slug(title: string): string {\n'
                    '  return title.replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");\n}\n'),
    "src/front.ts": ('import { parse } from "yaml";\n\n/** The title a note\'s front matter gives it, or an empty string. */\n'
                     'export function title(front: string): string {\n  const data: unknown = parse(front);\n'
                     '  if (typeof data === "object" && data !== null && "title" in data) {\n    return String(data.title);\n  }\n'
                     '  return "";\n}\n'),
    "tests/text.test.ts": ('import assert from "node:assert/strict";\nimport { describe, test } from "node:test";\n'
                           'import { slug } from "../src/text.ts";\n\ndescribe("slug", () => {\n'
                           '  test("punctuation", () => {\n    assert.equal(slug("hello, world"), "hello-world");\n  });\n\n'
                           '  test("edges", () => {\n    assert.equal(slug("--hello--"), "hello");\n  });\n});\n'),
    "tests/front.test.ts": ('import assert from "node:assert/strict";\nimport { test } from "node:test";\n'
                            'import { title } from "../src/front.ts";\n\ntest("front matter title", () => {\n'
                            '  assert.equal(title("title: Notes"), "Notes");\n});\n\ntest("no title", () => {\n'
                            '  assert.equal(title("draft: true"), "");\n});\n'),
    "package.json": TS_MANIFEST,
    "package-lock.json": TS_LOCK,
    "tsconfig.json": '{\n  "compilerOptions": { "strict": true, "module": "nodenext", "noEmit": true }\n}\n',
    "biome.json": '{\n  "formatter": { "lineWidth": 120 }\n}\n',
    "README.md": "# notes\n\nNote helpers. Run the tests with the factory test command.\n",
    "docs/guide.md": "# Guide\n\nSlugs join words with dashes.\n",
    ".github/workflows/ci.yml": "name: ci\non: [push]\n",
    ".gitignore": "node_modules/\n",
}
PY_FILES = py.FILES
TS_NETWORKED_EXTRA = {
    "src/links.ts": ('import { lookup } from "node:dns/promises";\n\n/** Whether a host name resolves. */\n'
                     'export async function resolves(host: string): Promise<boolean> {\n  try {\n    await lookup(host);\n'
                     '    return true;\n  } catch {\n    return false;\n  }\n}\n'),
    "tests/links.test.ts": ('import assert from "node:assert/strict";\nimport net from "node:net";\nimport { test } from "node:test";\n'
                            'import { resolves } from "../src/links.ts";\n\ntest("homepage resolves", async () => {\n'
                            '  assert.equal(await resolves("www.python.org"), true);\n});\n\n'
                            'test("reaches for the network and shrugs", async () => {\n'
                            '  await new Promise<void>((done) => {\n    const socket = net.connect({ host: "1.1.1.1", port: 443 });\n'
                            '    socket.on("error", () => done());\n    socket.on("connect", () => {\n      socket.destroy();\n      done();\n    });\n  });\n'
                            '  assert.ok(true);\n});\n'),
}

# -- the large fixtures (0053): enough test files, and tests per file, that random shadows are not certain -----------

PY_LARGE, TS_LARGE = "large-blog", "large-notes"
LARGE_GROUPS = 22  # generated test files, on top of the slug cases and the small fixture's own
STEPS = 24  # generated product functions


def _step(index: int) -> tuple[int, int]:
    return 2 + index % 5, index * 3 + 1  # value * factor + offset


def _tests_in(group: int) -> int:
    return 3 + group % 6  # 3 to 8


def _cases(group: int) -> list[tuple[int, int, int]]:
    """(step, input, expected) for each test of a group."""
    found = []
    for test in range(_tests_in(group)):
        step = (group * 7 + test * 5) % STEPS
        value = group + test + 1
        factor, offset = _step(step)
        found.append((step, value, value * factor + offset))
    return found


def _py_large() -> dict[str, str]:
    files = dict(PY_FILES)
    files["blog/numbers.py"] = '"""Small number helpers."""\n' + "".join(
        f'\n\ndef step_{i:02d}(value: int) -> int:\n    """Step {i}."""\n    return value * {_step(i)[0]} + {_step(i)[1]}\n'
        for i in range(STEPS))
    for group in range(LARGE_GROUPS):
        cases = _cases(group)
        names = sorted({f"step_{s:02d}" for s, _, _ in cases})
        body = "".join(f"\n    def test_step_{s:02d}_of_{v}(self) -> None:\n        self.assertEqual(step_{s:02d}({v}), {e})\n"
                       for s, v, e in cases)
        files[f"tests/test_numbers_{group:02d}.py"] = (f"import unittest\n\nfrom blog.numbers import {', '.join(names)}\n\n\n"
                                                      f"class Numbers{group:02d}Test(unittest.TestCase):{body}")
    files["tests/test_slug_cases.py"] = (
        "import unittest\n\nfrom blog.text import slug\n\n\nclass SlugCasesTest(unittest.TestCase):\n"
        "    def test_spaces(self) -> None:\n        self.assertEqual(slug(\"a b\"), \"a-b\")\n\n"
        "    def test_digits(self) -> None:\n        self.assertEqual(slug(\"post 42\"), \"post-42\")\n\n"
        "    def test_dashes(self) -> None:\n        self.assertEqual(slug(\"a--b\"), \"a-b\")\n\n"
        "    def test_trailing(self) -> None:\n        self.assertEqual(slug(\"end.\"), \"end\")\n\n"
        # Red on the base, as a merged red-first task leaves it: the change that lower-cases slugs must turn it green.
        "    def test_upper_case(self) -> None:\n        self.assertEqual(slug(\"Hello World\"), \"hello-world\")\n")
    return files


def _ts_large() -> dict[str, str]:
    files = dict(TS_FILES)
    files["src/numbers.ts"] = "/** Small number helpers. */\n" + "".join(
        f"\n/** Step {i}. */\nexport function step{i:02d}(value: number): number {{\n  return value * {_step(i)[0]} + {_step(i)[1]};\n}}\n"
        for i in range(STEPS))
    for group in range(LARGE_GROUPS):
        cases = _cases(group)
        names = sorted({f"step{s:02d}" for s, _, _ in cases})
        body = "\n".join(f'test("step {s:02d} of {v}", () => {{\n  assert.equal(step{s:02d}({v}), {e});\n}});\n' for s, v, e in cases)
        files[f"tests/numbers-{group:02d}.test.ts"] = ('import assert from "node:assert/strict";\nimport { test } from "node:test";\n'
                                                      f'import {{ {", ".join(names)} }} from "../src/numbers.ts";\n\n{body}')
    files["tests/slug-cases.test.ts"] = (
        'import assert from "node:assert/strict";\nimport { describe, test } from "node:test";\nimport { slug } from "../src/text.ts";\n\n'
        'describe("slug cases", () => {\n'
        '  test("spaces", () => {\n    assert.equal(slug("a b"), "a-b");\n  });\n\n'
        '  test("digits", () => {\n    assert.equal(slug("post 42"), "post-42");\n  });\n\n'
        '  test("dashes", () => {\n    assert.equal(slug("a--b"), "a-b");\n  });\n\n'
        '  test("trailing", () => {\n    assert.equal(slug("end."), "end");\n  });\n\n'
        '  test("upper case", () => {\n    assert.equal(slug("Hello World"), "hello-world");\n  });\n});\n')  # red on the base
    return files


FILES = {PY_REPOSITORY: PY_FILES, TS_REPOSITORY: TS_FILES, PY_NETWORKED: PY_FILES | py.NETWORKED_EXTRA,
         TS_NETWORKED: TS_FILES | TS_NETWORKED_EXTRA, PY_LARGE: _py_large(), TS_LARGE: _ts_large()}
PYTHON_REPOSITORIES = frozenset({PY_REPOSITORY, PY_NETWORKED, PY_LARGE})
SOURCE_GLOB = {PY_REPOSITORY: "blog/**", TS_REPOSITORY: "src/**", PY_NETWORKED: "blog/**", TS_NETWORKED: "src/**",
               PY_LARGE: "blog/**", TS_LARGE: "src/**"}
LOCK_FILES = {PY_REPOSITORY: ("requirements.lock",), TS_REPOSITORY: ("package-lock.json", "package.json"),
              PY_NETWORKED: ("requirements.lock",), TS_NETWORKED: ("package-lock.json", "package.json"),
              PY_LARGE: ("requirements.lock",), TS_LARGE: ("package-lock.json", "package.json")}
REPOSITORY_LOCKS = ((PY_REPOSITORY, py.LOCK, ""), (PY_NETWORKED, py.LOCK, ""), (TS_REPOSITORY, TS_LOCK, TS_MANIFEST),
                    (TS_NETWORKED, TS_LOCK, TS_MANIFEST), (PY_LARGE, py.LOCK, ""), (TS_LARGE, TS_LOCK, TS_MANIFEST))
TEST_WRITER_TASK = "task-tests"


def py_write_tree(root, files):
    """Seed a workspace with a fixture's files (no symlink; the TypeScript fixture has none)."""
    from pathlib import Path
    for name, text in files.items():
        path = Path(root) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def scopes(repository: str) -> dict[str, Scope]:
    source = SOURCE_GLOB[repository]
    return {
        "feature": Scope("task-feature", "feature", repository, (source,)),
        "feature-from-tests": Scope("task-feature-2", "feature", repository, (source,), tests_from=TEST_WRITER_TASK),
        "test-writer": Scope(TEST_WRITER_TASK, "test-writer", repository, ("tests/**",)),
        "characterisation": Scope("task-characterise", "characterisation", repository, ("tests/**",)),
        "dependency-update": Scope("task-deps", "dependency-update", repository, LOCK_FILES[repository]),
        "wide": Scope("task-wide", "feature", repository, ("**",)),
    }
