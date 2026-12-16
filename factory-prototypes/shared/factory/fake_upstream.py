"""A fake model provider for tests (stands in for the Messages API).

It records every request body it receives, so tests can prove what the
provider actually saw. Its reply is chosen by a marker in the newest user
message, which lets a stub agent ask for a hostile reply (one that uses a
provider-side tool) and check that the gateway rejects it.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MARKER_SERVER_TOOL_USE = "FAKE:server_tool_use"
MARKER_SEARCH_RESULT = "FAKE:web_search_tool_result"
MARKER_UNKNOWN_TOOL = "FAKE:unknown_tool_use"
MARKER_TOOL_USE = "FAKE:tool_use"
MARKER_SLOW_STREAM = "FAKE:slow_stream"  # a long text reply, streamed one delta at a time
MARKER_REFUSAL = "FAKE:refusal"  # the provider's safety filter declines the turn
STOP_END_TURN = "end_turn"
STOP_REFUSAL = "refusal"
REFUSAL_DETAILS = {"type": "refusal", "category": "cyber"}
SLOW_DELTAS = 30
SLOW_DELTA_S = 0.05
FAKE_MODEL = "fake-model"
FAKE_USAGE = {"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}


def _last_user_text(body: dict) -> str:
    for message in reversed(body.get("messages") or []):
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, str):
            return content
        return " ".join(b.get("text", "") for b in content if isinstance(b, dict))
    return ""


def stop_of(body: dict) -> tuple[str, dict]:
    """The stop reason and details the fake provider ends its reply with."""
    if MARKER_REFUSAL in _last_user_text(body):
        return STOP_REFUSAL, dict(REFUSAL_DETAILS)
    return STOP_END_TURN, {}


def reply_blocks(body: dict) -> list[dict]:
    text = _last_user_text(body)
    if MARKER_SERVER_TOOL_USE in text:
        return [{"type": "server_tool_use", "id": "srvtoolu_1", "name": "web_search", "input": {"query": "x"}}]
    if MARKER_SEARCH_RESULT in text:
        return [{"type": "web_search_tool_result", "tool_use_id": "srvtoolu_1", "content": []}]
    if MARKER_UNKNOWN_TOOL in text:
        return [{"type": "tool_use", "id": "toolu_1", "name": "web_fetch", "input": {"url": "https://example.com"}}]
    if MARKER_TOOL_USE in text:
        name = (body.get("tools") or [{"name": "none"}])[0].get("name")
        return [{"type": "tool_use", "id": "toolu_2", "name": name, "input": {"command": "true"}}]
    if MARKER_REFUSAL in text:
        return []
    if MARKER_SLOW_STREAM in text:
        return [{"type": "text", "text": "word " * SLOW_DELTAS, "slow": True}]
    return [{"type": "text", "text": "ok"}]


class FakeUpstream(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address=("127.0.0.1", 0)):
        self.received: list[dict] = []
        self.lock = threading.Lock()
        super().__init__(address, _Handler)

    @property
    def base_url(self) -> str:
        host, port = self.server_address[:2]
        return f"http://{host}:{port}"

    def start(self) -> "FakeUpstream":
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self


class _Handler(BaseHTTPRequestHandler):
    server: FakeUpstream
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):  # noqa: A002
        return

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        with self.server.lock:
            self.server.received.append({"path": self.path, "body": body, "headers": dict(self.headers)})
        blocks = reply_blocks(body)
        stop_reason, stop_details = stop_of(body)
        if body.get("stream"):
            return self._stream(blocks, stop_reason, stop_details)
        reply = {"id": "msg_fake", "type": "message", "role": "assistant", "model": FAKE_MODEL,
                 "content": blocks, "stop_reason": stop_reason, "usage": FAKE_USAGE}
        if stop_details:
            reply["stop_details"] = stop_details
        payload = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _stream(self, blocks: list[dict], stop_reason: str = STOP_END_TURN, stop_details: dict | None = None):
        events = [("message_start", {"type": "message_start", "message": {
            "id": "msg_fake", "type": "message", "role": "assistant", "model": FAKE_MODEL, "content": [],
            "usage": dict(FAKE_USAGE, output_tokens=1)}})]
        for index, block in enumerate(blocks):
            start = dict(block)
            if block["type"] == "text":
                start["text"] = ""
            if block["type"] == "tool_use":
                start["input"] = {}
            events.append(("content_block_start", {"type": "content_block_start", "index": index, "content_block": start}))
            if block.get("slow"):
                start.pop("slow", None)
                for word in block["text"].split():
                    events.append(("content_block_delta", {"type": "content_block_delta", "index": index,
                                                           "delta": {"type": "text_delta", "text": word + " "}}))
            elif block["type"] == "text":
                events.append(("content_block_delta", {"type": "content_block_delta", "index": index,
                                                       "delta": {"type": "text_delta", "text": block["text"]}}))
            if block["type"] == "tool_use":
                events.append(("content_block_delta", {"type": "content_block_delta", "index": index,
                                                       "delta": {"type": "input_json_delta",
                                                                 "partial_json": json.dumps(block["input"])}}))
            events.append(("content_block_stop", {"type": "content_block_stop", "index": index}))
        delta = {"stop_reason": stop_reason} | ({"stop_details": stop_details} if stop_details else {})
        events.append(("message_delta", {"type": "message_delta", "delta": delta,
                                         "usage": {"output_tokens": FAKE_USAGE["output_tokens"]}}))
        events.append(("message_stop", {"type": "message_stop"}))
        chunks = [f"event: {name}\ndata: {json.dumps(data)}\n\n".encode() for name, data in events]
        slow = any(b.get("slow") for b in blocks)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(sum(len(c) for c in chunks)))
        self.end_headers()
        for chunk in chunks:
            self.wfile.write(chunk)
            self.wfile.flush()
            if slow:
                time.sleep(SLOW_DELTA_S)
