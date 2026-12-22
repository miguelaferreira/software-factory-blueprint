"""The two product repositories, frozen by hash: `Markdown` from its source release, and `fixture-notes` as it is.

The release is an untrusted download. It is pinned by the archive's SHA-256, read with `tarfile` on the host and never
run there; only regular files are taken, agent configuration is left out (0013's list), and what remains is pinned again
by one hash over the prepared tree. Nothing of it is committed here but this pin and the planted faults.
"""

from __future__ import annotations

import hashlib
import io
import re
import subprocess
import tarfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from adapters.remote.local_bare.adapter import LocalBare
from adapters.state.interface import StatePin
from factory.workspace_handoff import is_agent_config
from p14.gitutil import git
from p14.merge import MergeIdentity
from p14.store import ROOT
from p15 import fixture as p15_fixture

STATE = ROOT / ".factory" / "p2"
SOURCES = STATE / "sources"
FAULTS = Path(__file__).resolve().parents[2] / "faults"
MARKDOWN, NOTES = "markdown", p15_fixture.TS_REPOSITORY
BRANCH = "main"
ARCHIVE = "markdown-3.11.4.tar.gz"
ARCHIVE_URL = "https://files.pythonhosted.org/packages/1c/ff/8644daa33bfdf552c9cfec8d1fc2c690f57a347808f62c406ac6557329c2/markdown-3.11.4.tar.gz"
ARCHIVE_SHA256 = "c911a757f33d64a2578bed2d20c57e007b2aedd8a67bceabd593b31143d54ead"
ARCHIVE_TOP = "markdown-3.11.4/"
MAX_ARCHIVE = 4 << 20
# What a release archive holds and a checkout does not, and the documentation site's theme. `Markdown.egg-info/` stays:
# it holds the entry points the package finds its extensions by, which an installed checkout would have.
LEFT_OUT = ("PKG-INFO", "setup.cfg", ".zensical/")
# One test file decides with `load_tests` which of its tests run, which G2's static manifest refuses (0046). The hook
# only keeps an imported class from running twice, so the frozen copy goes without it.
DYNAMIC_TESTS = "tests/test_syntax/extensions/test_md_in_html.py"
# A generated test that skips is a failure to G2, since no manifest can say it is a known skip. This one always skips.
LEGACY_TESTS = "tests/test_legacy.py"
EXCLUDED = re.compile(r"\n *exclude = \['codehilite'\]\n")
SKIPPED_FIXTURES = ("tests/extensions/codehilite.txt", "tests/extensions/codehilite.html")
LOAD_TESTS = re.compile(r"\n\ndef load_tests\(.*\Z", re.S)
LOCK_FILE = "requirements.lock"
# The package needs no other; one of its test files imports PyYAML, pinned here exactly as `fixture-blog` pins it.
LOCK_TEXT = p15_fixture.PY_FILES[LOCK_FILE]
DOMAIN = b"factory-p2-repository-v1\0"


class SourceChanged(RuntimeError):
    """The archive or the prepared tree is not the one that was pinned."""


@dataclass(frozen=True)
class Repository:
    name: str
    ecosystem: str
    size: str  # the size class measurements are reported by
    files: dict[str, bytes]

    @property
    def sha256(self) -> str:
        digest = hashlib.sha256(DOMAIN)
        for name in sorted(self.files):
            digest.update(name.encode() + b"\0" + hashlib.sha256(self.files[name]).digest())
        return digest.hexdigest()

    def text(self) -> dict[str, str]:
        found = {}
        for name, data in self.files.items():
            try:
                found[name] = data.decode()
            except UnicodeDecodeError:
                continue
        return found


def archive(fetch: bool = True) -> bytes:
    """The pinned archive, from the local copy or from the package index."""
    path = SOURCES / ARCHIVE
    if not path.is_file():
        if not fetch:
            raise FileNotFoundError(f"{path}: run `make p2-source` once")
        with urllib.request.urlopen(ARCHIVE_URL, timeout=60) as response:  # noqa: S310 - a constant https address
            data = response.read(MAX_ARCHIVE + 1)
        _check(data)
        SOURCES.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    data = path.read_bytes()
    _check(data)
    return data


def _check(data: bytes) -> None:
    found = hashlib.sha256(data).hexdigest()
    if found != ARCHIVE_SHA256:
        raise SourceChanged(f"the archive hashes to {found}, the pin is {ARCHIVE_SHA256}")


def upstream(data: bytes | None = None) -> dict[str, bytes]:
    """Every regular file of the release that a checkout would hold, by path."""
    files = {}
    with tarfile.open(fileobj=io.BytesIO(archive() if data is None else data), mode="r:gz") as tar:
        for member in tar:
            if member.isdir():
                continue
            name = member.name.removeprefix(ARCHIVE_TOP)
            path = PurePosixPath(name)
            if not member.isfile() or name == member.name or path.is_absolute() or ".." in path.parts:
                raise SourceChanged(f"the archive holds {member.name!r}, which is not a plain file inside {ARCHIVE_TOP}")
            if name.startswith(LEFT_OUT) or is_agent_config(path):
                continue
            files[name] = tar.extractfile(member).read()  # type: ignore[union-attr]
    for name in SKIPPED_FIXTURES:
        del files[name]
    return files | {LOCK_FILE: LOCK_TEXT.encode(), DYNAMIC_TESTS: _without(LOAD_TESTS, files, DYNAMIC_TESTS, ""),
                    LEGACY_TESTS: _without(EXCLUDED, files, LEGACY_TESTS, "\n")}


def _without(pattern: re.Pattern[str], files: dict[str, bytes], name: str, new: str) -> bytes:
    text, removed = pattern.subn(new, files[name].decode())
    if removed != 1:
        raise SourceChanged(f"{name}: expected one place to change and found {removed}")
    return text.encode()


def patched(files: dict[str, bytes], patches: list[bytes]) -> dict[str, bytes]:
    """`files` with each patch applied in order, through a scratch git index: nothing is written into a work tree."""
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder) / "repo"
        write_files(work, files)
        git(["init", "-q"], cwd=work)
        for patch in patches:
            git(["apply", "--whitespace=nowarn", "-"], cwd=work, input=patch)
        return {p.relative_to(work).as_posix(): p.read_bytes() for p in sorted(work.rglob("*"))
                if p.is_file() and ".git" not in p.relative_to(work).parts}


def markdown(faults: bool = True) -> Repository:
    patches = [p.read_bytes() for p in sorted(FAULTS.glob("*.patch"))] if faults else []
    files = upstream()
    return Repository(MARKDOWN, "python", "larger", patched(files, patches) if patches else files)


def notes() -> Repository:
    return Repository(NOTES, "typescript", "small", {name: text.encode() for name, text in p15_fixture.TS_FILES.items()})


def repository(name: str) -> Repository:
    return {MARKDOWN: markdown, NOTES: notes}[name]()


def write_files(root: Path, files: dict[str, bytes]) -> None:
    for name, data in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def seed(root: Path, files: dict[str, bytes], identity: MergeIdentity, state: StatePin) -> tuple[LocalBare, str]:
    """A protected local bare remote with one commit of `files`: the only kind of remote P2 pushes to."""
    remote = LocalBare(root / "remote.git").init(BRANCH)
    checkout = root / "seed"
    write_files(checkout, files)
    who = {"GIT_AUTHOR_NAME": "Operator", "GIT_AUTHOR_EMAIL": "op@factory.invalid", "GIT_COMMITTER_NAME": "Operator",
           "GIT_COMMITTER_EMAIL": "op@factory.invalid", "GIT_DIR": str(checkout / ".git"), "GIT_WORK_TREE": str(checkout)}
    git(["init", "-q", f"--initial-branch={BRANCH}", str(checkout)])
    git(["add", "-A", "-f"], env=who)
    git(["commit", "-q", "-m", "Seed the product repository"], env=who)
    git(["push", "-q", remote.url, f"{BRANCH}:{BRANCH}"], env=who)
    base = remote.tip(BRANCH)
    remote.protect(BRANCH, identity.allowed_signers, state)
    return remote, base


def clone(remote: LocalBare, to: Path) -> Path:
    subprocess.run(["git", "clone", "-q", "--bare", remote.url, str(to)], check=True, capture_output=True)
    return to


if __name__ == "__main__":
    _check(archive())
    for each in (markdown(), notes()):
        print(f"{each.name}: {len(each.files)} files, sha256 {each.sha256}")
