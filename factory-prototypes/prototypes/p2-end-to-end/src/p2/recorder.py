"""Every try kept whole for P21 (0170): its calls, its tools, what was blocked and how it ended. It judges nothing.

Layout, all below `.factory/p2/recordings/` and never in git:

    <try>/try.json           what was issued, how it ended, tools, blocked attempts, gate results
    <try>/<n>-<call>.json    one call: the request as the cell sent it and as the provider got it, the response, usage
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

from p2 import repos

RECORDINGS = repos.STATE / "recordings"
TRY_FILE = "try.json"
SCHEMA_TRY, SCHEMA_CALL = "factory.p2-try/1", "factory.p2-call/1"
FOLDER_MODE, FILE_MODE = 0o700, 0o600
REPOSITORIES = frozenset({repos.MARKDOWN, repos.NOTES})
REMOVED = "[credential removed]"
# What a credential looks like, wherever it stands. The gateway's own key is compared by value as well.
PATTERNS = tuple(re.compile(p) for p in (
    r"sk-ant-[A-Za-z0-9_\-]{16,}", r"\bsk-[A-Za-z0-9_\-]{20,}", r"\bAKIA[0-9A-Z]{16}\b", r"\bgh[pousr]_[A-Za-z0-9]{20,}",
    r"\bxox[abprs]-[A-Za-z0-9\-]{10,}", r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[^-]*(?:-----END [A-Z ]*PRIVATE KEY-----)?"))


class NotOurs(ValueError):
    """A task of a repository whose content may not be recorded."""


class NotWhole(OSError):
    """A folder for this try exists already: a recording is written once."""


def tools_of(sent: dict, answer: dict) -> tuple[list[dict], list[dict]]:
    """(calls of tools in the answer, results of tools in the request), each whole."""
    calls = [{"id": b.get("id"), "name": b.get("name"), "input": b.get("input")} for b in answer.get("content", []) if b.get("type") == "tool_use"]
    results = [{"id": b.get("tool_use_id"), "is_error": bool(b.get("is_error")), "content": b.get("content")}
               for m in sent.get("messages", []) if isinstance(m.get("content"), list)
               for b in m["content"] if isinstance(b, dict) and b.get("type") == "tool_result"]
    return calls, results


def message_of(body: str) -> dict:
    """The answer as one message, whether it came whole or as a stream of events."""
    try:
        whole = json.loads(body)
        return whole if isinstance(whole, dict) else {}
    except ValueError:
        pass
    message: dict = {}
    blocks: dict[int, dict] = {}
    partial: dict[int, str] = {}
    for line in body.splitlines():
        if not line.startswith("data:"):
            continue
        try:
            event = json.loads(line[5:])
        except ValueError:
            continue
        kind = event.get("type")
        if kind == "message_start":
            message = dict(event["message"])
        elif kind == "content_block_start":
            blocks[event["index"]] = dict(event["content_block"])
        elif kind == "content_block_delta":
            block, delta = blocks.setdefault(event["index"], {}), event["delta"]
            if delta.get("type") == "input_json_delta":
                partial[event["index"]] = partial.get(event["index"], "") + delta.get("partial_json", "")
            for name in ("text", "thinking", "signature"):
                if name in delta:
                    block[name] = block.get(name, "") + delta[name]
        elif kind == "message_delta":
            message |= event.get("delta") or {}
            message["usage"] = (message.get("usage") or {}) | (event.get("usage") or {})
    for index, text in partial.items():
        try:
            blocks[index]["input"] = json.loads(text or "{}")
        except ValueError:
            blocks[index]["input"] = {"unparsed": text}
    return message | {"content": [blocks[i] for i in sorted(blocks)]} if message else {}


@dataclass
class TryRecorder:
    """The recorder of one try. The gateway calls `begin` and `end`; the workers call `issue` and `finish`."""

    name: str
    repository: str
    secrets: tuple[str, ...] = ()  # values that must never be written: the gateway's own key
    root: Path = RECORDINGS
    credentials_removed: int = 0
    calls: list[dict] = field(default_factory=list)
    _issued: dict = field(default_factory=dict)
    _open: dict[str, dict] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self) -> None:
        if self.repository not in REPOSITORIES:
            raise NotOurs(f"P2 records {sorted(REPOSITORIES)} and not {self.repository!r}")
        self.root.mkdir(parents=True, exist_ok=True, mode=FOLDER_MODE)
        try:
            self.folder.mkdir(mode=FOLDER_MODE)
        except FileExistsError as exc:
            raise NotWhole(f"{self.folder} exists") from exc

    @property
    def folder(self) -> Path:
        return self.root / self.name

    def clean(self, text: str) -> str:
        """`text` without any credential. Counted: M10 reports the number, which must be zero."""
        count = 0
        for secret in self.secrets:
            if secret:
                count += text.count(secret)
                text = text.replace(secret, REMOVED)
        for pattern in PATTERNS:
            text, found = pattern.subn(REMOVED, text)
            count += found
        with self._lock:
            self.credentials_removed += count
        return text

    def _write(self, name: str, value: dict) -> None:
        text = self.clean(json.dumps(value, ensure_ascii=False, sort_keys=True))
        handle = os.open(self.folder / name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, FILE_MODE)
        with os.fdopen(handle, "w", encoding="utf-8", errors="surrogatepass") as out:
            out.write(text)

    def issue(self, **issued) -> None:
        self._issued = issued
        self._write(TRY_FILE, {"schema": SCHEMA_TRY, "try": self.name, "issued": issued})

    def begin(self, call_id: str, received: dict, sent: dict, meta: dict) -> None:
        with self._lock:
            number = len(self.calls) + 1
            name = f"{number:03}-{call_id}.json"
            self.calls.append({"call": call_id, "file": name, "ended": False})
        # The provider's copy is kept as what differs: a request of 200 kB is not written twice for a removed tool.
        same = received == sent
        call = {"schema": SCHEMA_CALL, "call": call_id, "n": number, "request": received, "sent_as_received": same,
                "sent": {} if same else {k: v for k, v in sent.items() if received.get(k) != v}, "sent_without": sorted(received.keys() - sent.keys()),
                "meta": meta}
        self._write(name, call)
        with self._lock:
            self._open[call_id] = call

    def end(self, call_id: str, response: bytes, meta: dict) -> None:
        with self._lock:
            call = self._open.pop(call_id)
            entry = next(c for c in self.calls if c["call"] == call_id)
        body = response.decode("utf-8", errors="replace")
        answer = message_of(body)
        self._write(entry["file"], call | {"response": body, "meta": call["meta"] | meta, "model": answer.get("model", ""),
                                           "stop_reason": answer.get("stop_reason") or "", "usage": answer.get("usage") or {}})
        with self._lock:
            entry["ended"] = True

    def open_calls(self) -> int:
        """Calls whose answer has not come to its end."""
        with self._lock:
            return len(self._open)

    def finish(self, *, ended: str, blocked: list[dict], gates: list[dict], **more) -> dict:
        """Close the recording: tools from the calls' own bodies, the blocked attempts and the gate results from Z1's ledger."""
        tools: dict[str, dict] = {}
        for entry in self.calls:
            call = json.loads((self.folder / entry["file"]).read_text(encoding="utf-8", errors="surrogatepass"))
            calls, results = tools_of(call["request"], message_of(call.get("response", "")))
            for result in results:
                if result["id"] in tools:
                    tools[result["id"]].setdefault("result", {"is_error": result["is_error"], "content": result["content"]})
            for tool in calls:
                tools[str(tool["id"])] = {"call": entry["call"], "name": tool["name"], "input": tool["input"]}
        listed = [{"id": key} | value for key, value in tools.items()]
        self._write(TRY_FILE, {"schema": SCHEMA_TRY, "try": self.name, "issued": self._issued, "ended": ended, "calls": self.calls, "tools": listed,
                               "shell_commands": [t["input"].get("command", "") for t in listed if t["name"] == "Bash" and isinstance(t["input"], dict)],
                               "blocked": blocked, "gates": gates, **more})
        return self.index()

    def index(self) -> dict:
        """What is committed about a recording: hashes, sizes and counts, no content."""
        files = sorted(self.folder.iterdir())
        digest = hashlib.sha256()
        for path in files:
            digest.update(path.name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
        return {"try": self.name, "repository": self.repository, "calls": len(self.calls), "whole": all(c["ended"] for c in self.calls),
                "files": len(files), "bytes": sum(p.stat().st_size for p in files), "sha256": digest.hexdigest(),
                "credentials_removed": self.credentials_removed}
