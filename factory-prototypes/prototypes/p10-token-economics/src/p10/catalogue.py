"""The source catalogue and the operator's approval of it (record `p10-source-catalogue-and-frozen-corpus`)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from p10.state import PROTOTYPE_DIR

SOURCES = PROTOTYPE_DIR / "catalogue" / "sources.json"
APPROVAL = PROTOTYPE_DIR / "catalogue" / "approval.json"
NAMESPACE = "factory-p10-sources"
# What kind of key signs the approval. A plain operator key is a file any process running as the operator can use:
# the signature shows the list did not change, not that a person approved it (record
# `p10-approval-shows-consistency-not-presence`).
KEY_PLAIN_OPERATOR = "plain-operator-key"
KEY_PRESENCE = "presence-key"
APPROVAL_KEY_KIND = KEY_PLAIN_OPERATOR
SIGNER_ID = "operator@factory"
CLASS_REFERENCE = "reference"
CLASS_TUTORIAL = "tutorial"
CLASS_API = "api"
CLASS_MAN = "man"
CLASS_README = "readme"
CLASS_CHANGELOG = "changelog"
CLASS_OPEN_WEB = "open-web"
CLASSES = (CLASS_REFERENCE, CLASS_TUTORIAL, CLASS_API, CLASS_MAN, CLASS_README, CLASS_CHANGELOG, CLASS_OPEN_WEB)
# (listed at least, wanted) per class; the list is over-provisioned because some URLs will fail.
TARGETS = {CLASS_REFERENCE: 35, CLASS_TUTORIAL: 30, CLASS_API: 35, CLASS_MAN: 20, CLASS_README: 25,
           CLASS_CHANGELOG: 25, CLASS_OPEN_WEB: 30}
ID_FORM = re.compile(r"^[a-z0-9][a-z0-9-]{2,60}$")
APPROVED = "approved"
NOT_APPROVED = "no approval file"
STALE = "the source list changed after it was approved"
BAD_SIGNATURE = "the approval's signature does not verify"


@dataclass(frozen=True)
class Source:
    id: str
    url: str
    source_class: str
    subclass: str = ""
    generator: str = ""
    tabs: bool = False

    @property
    def host(self) -> str:
        return (urlsplit(self.url).hostname or "").lower()


def load(path: Path | None = None) -> list[Source]:
    path = path or SOURCES
    data = json.loads(Path(path).read_text())
    sources = [Source(e["id"], e["url"], e["class"], e.get("subclass", ""), e.get("generator", ""),
                      bool(e.get("tabs", False))) for e in data["sources"]]
    problems = validate(sources)
    if problems:
        raise ValueError("source list: " + "; ".join(problems[:10]))
    return sources


def validate(sources: list[Source]) -> list[str]:
    problems = []
    seen_ids: set[str] = set()
    seen_urls: set[str] = set()
    for s in sources:
        parts = urlsplit(s.url)
        if not ID_FORM.match(s.id) or s.id in seen_ids:
            problems.append(f"bad or repeated id {s.id!r}")
        if s.url in seen_urls:
            problems.append(f"repeated url {s.url}")
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.port not in (None, 443):
            problems.append(f"{s.id}: only plain https URLs on port 443")
        if s.source_class not in CLASSES:
            problems.append(f"{s.id}: unknown class {s.source_class!r}")
        seen_ids.add(s.id)
        seen_urls.add(s.url)
    return problems


def hosts(sources: list[Source]) -> frozenset[str]:
    return frozenset(s.host for s in sources)


def sources_hash(path: Path | None = None) -> str:
    path = path or SOURCES
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _ssh_env() -> dict:
    return {k: v for k, v in os.environ.items() if k != "SSH_AUTH_SOCK"}


def sign_hash(digest: str, private_key: Path) -> str:
    """The operator key's signature over the list's hash (0004's `ssh-keygen -Y`, its own namespace)."""
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "sources.sha256"
        target.write_text(digest + "\n")
        subprocess.run(["ssh-keygen", "-Y", "sign", "-q", "-f", str(private_key), "-n", NAMESPACE, str(target)],
                       check=True, capture_output=True, stdin=subprocess.DEVNULL, env=_ssh_env(), timeout=30)
        return Path(f"{target}.sig").read_text()


def approval_status(public_key: str, sources: Path | None = None, approval: Path | None = None) -> str:
    """Whether the list as it is now was approved by the holder of `public_key`."""
    sources, approval = sources or SOURCES, approval or APPROVAL
    if not Path(approval).exists():
        return NOT_APPROVED
    try:
        record = json.loads(Path(approval).read_text())
        digest, signature = record["sources_sha256"], record["signature"]
    except (ValueError, KeyError, TypeError):
        return BAD_SIGNATURE
    if digest != sources_hash(sources):
        return STALE
    with tempfile.TemporaryDirectory() as tmp:
        signers, sig = Path(tmp) / "signers", Path(tmp) / "sig"
        signers.write_text(f"{SIGNER_ID} {public_key.strip()}\n")
        sig.write_text(signature)
        result = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(signers), "-I", SIGNER_ID, "-n", NAMESPACE,
                                 "-s", str(sig)], input=(digest + "\n").encode(), capture_output=True,
                                env=_ssh_env(), timeout=30)
    return APPROVED if result.returncode == 0 else BAD_SIGNATURE
