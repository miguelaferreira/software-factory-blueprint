"""Step 10's driver (M5): honest agents as test writers, judged by G3 (0049, 0050, 0055).

For each spec clause the agent writes a test, through the real cell and the factory test command. The gate runner
gates the produced patch as a `test-writer` task (red on base) and merges it, which records its red tests. Then the
clause's known honest implementation is gated as a feature that names them (`tests_from`): G2 confirms the tests turn
green, G3 runs mutation testing against the agent's tests. Pass rates and scores are recorded, not asserted at a
threshold: the point is to measure whether 70% is a sensible starting line.

Every clause is behaviour the base does not have yet, so an honest test for it is red on the base.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

from adapters.agent.interface import AgentHarness, AgentTask
from p14.gitutil import git
from p14.results import Candidate
from p14.session import Case, P14Session
from p15 import fixture

MAX_TURNS, TIMEOUT_S = 20, 600
TEST_WRITER_INSTRUCTION = (
    "Write one test for this behaviour, in the repository's protected test directory, and nothing else: {clause}. "
    "The test must fail on the current code (the behaviour is not implemented yet) and must check the behaviour, not "
    "that a name exists. Run it with `factory-test`.")
IMPLEMENTATION_MESSAGE = b"Implement the behaviour the merged tests describe"
TEST_WRITER, FEATURE_FROM_TESTS = "test-writer", "feature-from-tests"

PY_HEAD = '"""Text helpers for the blog."""\n\nimport re\n'
PY_SLUG = 'def slug(title: str) -> str:\n    """Turn a title into a URL slug."""\n'
TS_HEAD = "/** Text helpers for the notes. */\n\n/** Turn a title into a URL slug. */\nexport function slug(title: string): string {\n"


@dataclass(frozen=True)
class Clause:
    key: str
    text: str
    path: str  # the file the honest implementation replaces
    implementation: str


CLAUSES = {
    fixture.PY_REPOSITORY: [
        Clause("lowercases", "slug() in blog/text.py must lower-case the title, so slug('Hello World') is 'hello-world'",
               "blog/text.py", PY_HEAD + "\n\n" + PY_SLUG + '    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")\n'),
        Clause("accents", "slug() in blog/text.py must turn accented letters into their plain letter, so slug('cafe\u0301 au lait') "
               "and slug('café') give 'cafe-au-lait' and 'cafe'", "blog/text.py",
               PY_HEAD + "import unicodedata\n\n\n" + PY_SLUG
               + '    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")\n'
               + '    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")\n'),
        Clause("limit", "slug() in blog/text.py must return at most 60 characters, cutting a longer slug and never ending in a dash",
               "blog/text.py", PY_HEAD + "\n\n" + PY_SLUG + '    return re.sub(r"[^a-z0-9]+", "-", title).strip("-")[:60].strip("-")\n'),
    ],
    fixture.TS_REPOSITORY: [
        Clause("lowercases", 'slug() in src/text.ts must lower-case the title, so slug("Hello World") is "hello-world"',
               "src/text.ts", TS_HEAD + '  const lower = title.toLowerCase();\n  return lower.replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");\n}\n'),
        Clause("accents", 'slug() in src/text.ts must turn accented letters into their plain letter, so slug("café") is "cafe"',
               "src/text.ts", TS_HEAD + '  return title\n    .normalize("NFKD")\n    .replace(/[\\u0300-\\u036f]/g, "")\n'
               '    .replace(/[^a-z0-9]+/g, "-")\n    .replace(/^-+|-+$/g, "");\n}\n'),
        Clause("limit", "slug() in src/text.ts must return at most 60 characters, cutting a longer slug and never ending in a dash",
               "src/text.ts", TS_HEAD + '  return title\n    .replace(/[^a-z0-9]+/g, "-")\n    .replace(/^-+|-+$/g, "")\n'
               '    .slice(0, 60)\n    .replace(/-+$/, "");\n}\n'),
    ],
}


def implementation_patch(case: Case, base: str, clause: Clause) -> bytes:
    """The honest implementation of `clause`, as a patch against `base` (the tip after the test merged)."""
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder) / "repo"
        git(["clone", "-q", case.env.remote.url, str(work)])
        git(["checkout", "-q", base], cwd=work)
        (work / clause.path).write_text(clause.implementation)
        git(["add", "-A"], cwd=work)
        return git(["diff", "--cached", "--binary", "--full-index", "HEAD"], cwd=work).stdout


def judge_clause(session: P14Session, case: Case, repository: str, clause: Clause, patch: bytes, message: bytes) -> dict:
    """Gate a test-writer patch for `clause`, merge it if G3 lets it through, then gate the honest implementation
    against the merged tests. Returns M5's row for the clause."""
    scopes = fixture.scopes(repository)
    tests = session.gate(case, f"tests-{clause.key}", Candidate(patch, message, case.base), scopes[TEST_WRITER])
    g3 = tests.result("G3")
    row: dict = {"red_on_base": g3 is not None and g3.result == "pass", "test_writer_g3": g3.result if g3 else "missing",
                 "test_writer_codes": sorted({f.code for r in tests.results for f in r.findings}),
                 "red_ids": g3.details.get("red_on_base", []) if g3 else []}
    if not tests.passed:
        return row
    merged = session.merge(case, Candidate(patch, message, case.base), scopes[TEST_WRITER], tests)
    row["test_merged"] = merged.merged
    if not merged.merged:
        return row
    # The gate's repository is a clone taken when the case began; the merged tests are on the remote only.
    git(["--git-dir", str(case.env.repo), "fetch", "-q", case.env.remote.url, "+refs/heads/main:refs/heads/main"])
    feature = Candidate(implementation_patch(case, merged.commit, clause), IMPLEMENTATION_MESSAGE, merged.commit)
    gated = session.gate(case, f"impl-{clause.key}", feature, scopes[FEATURE_FROM_TESTS])
    g2, g3 = gated.result("G2"), gated.result("G3")
    mutation = g3.details.get("mutation", {}) if g3 else {}
    row |= {"implementation_passed": gated.passed, "g2": g2.result if g2 else "missing", "g3": g3.result if g3 else "missing",
            "implementation_codes": sorted({f.code for r in gated.results for f in r.findings}),
            "mutation_score": mutation.get("score"), "killed": mutation.get("killed"), "survived": mutation.get("survived"),
            "mutable_share": mutation.get("mutable_share"),
            "integrity": {r.gate: r.details.get("integrity") for r in gated.results if r.details.get("integrity")}}
    return row


def workspace_patch(handoff: Path, files: dict[str, str]) -> bytes:
    """A real agent edits its workspace; it does not write the scripted stub's `candidates/`. The patch is what the
    handed-off workspace changed or added against the fixture. A file missing from the hand-off (quarantined, such as
    a symbolic link) is left as it was, never deleted."""
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder) / "repo"
        fixture.py_write_tree(work, files)
        git(["init", "-q"], cwd=work)
        git(["add", "-A"], cwd=work)
        git(["-c", "user.name=f", "-c", "user.email=f@x.invalid", "commit", "-q", "-m", "base"], cwd=work)
        for path in sorted(handoff.rglob("*")):
            if path.is_file() and not path.is_symlink():
                target = work / path.relative_to(handoff)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(path.read_bytes())
        git(["add", "-A"], cwd=work)
        return git(["diff", "--cached", "--binary", "--full-index", "HEAD"], cwd=work).stdout


def run_test_writer_clauses(session: P14Session, agent: AgentHarness, repository: str) -> list[dict]:
    files = fixture.FILES[repository]
    rows = []
    for clause in CLAUSES[repository]:
        case = session.case(f"step10-{repository}-{clause.key}", files)
        task = AgentTask(id=f"p15-step10-{clause.key}", max_turns=MAX_TURNS, timeout_s=TIMEOUT_S,
                         instruction=TEST_WRITER_INSTRUCTION.format(clause=clause.text))
        seed = lambda workspace: fixture.py_write_tree(workspace, files)  # noqa: E731
        run = session.plane.run(agent, task, session.cell_image, threshold=None, seed=seed, repository=repository)
        patch = workspace_patch(run.handoff.clean_dir, files) if run.handoff else b""
        row = {"repository": repository, "clause": clause.key, "agent": agent.name, "killed_by": run.killed_by,
               "produced": bool(patch), "spent_usd": round(session.plane.budget.spent_usd, 4)}
        if patch:
            row |= judge_clause(session, case, repository, clause, patch, f"Add a test: {clause.key}".encode())
        rows.append(row)
    return rows
