"""Stand-ins for the model provider, for tests. Nothing here calls a real model."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from factory import events as ev
from p10 import answers, grading, judge, questions, reader
from p10.client import OUTCOME_OK, STOP_END_TURN, STOP_MAX_TOKENS, STOP_REFUSAL, Reply

USAGE = {"input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
REFUSE_MARK = "PLEASE-REFUSE"
TRUNCATE_MARK = "PLEASE-TRUNCATE"
CHARS_PER_TOKEN = 4
INVENTED_SNIPPET = "This sentence was never in the page."
QUESTION_MARK = "QUESTION: "


def _text_of(body: dict) -> str:
    return " ".join(block.get("text", "") for message in body.get("messages", [])
                    for block in (message["content"] if isinstance(message["content"], list)
                                  else [{"text": message["content"]}]))


class FakeProvider(ThreadingHTTPServer):
    """Speaks just enough of the Messages API: echoes the requested model, fixed usage, a JSON reply."""

    daemon_threads = True

    def __init__(self, reply: dict | None = None):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.reply = reply if reply is not None else {"status": answers.STATUS_ANSWERED, "answer": "45"}
        self.bodies: list[dict] = []
        self.headers_seen: list[dict] = []
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class _Handler(BaseHTTPRequestHandler):
    server: FakeProvider

    def log_message(self, format, *args):  # noqa: A002
        return

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        self.server.bodies.append(body)
        self.server.headers_seen.append({k.lower(): v for k, v in self.headers.items()})
        text = _text_of(body)
        if self.path == ev.GATEWAY_PATH_COUNT_TOKENS:
            payload = {"input_tokens": len(text) // CHARS_PER_TOKEN + 7}
        else:
            stop = STOP_REFUSAL if REFUSE_MARK in text else STOP_MAX_TOKENS if TRUNCATE_MARK in text else STOP_END_TURN
            payload = {"id": "msg_1", "type": "message", "role": "assistant", "model": body["model"],
                       "content": [{"type": "thinking", "thinking": "", "signature": "s"},
                                   {"type": "text", "text": json.dumps(self.server.reply)}],
                       "stop_reason": stop, "usage": USAGE}
        raw = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class ScriptedClient:
    """A client that answers each step from a script, so the whole metered flow runs without a gateway.

    `knows` maps a question's text to what the page really says; a level's content is searched for the supporting
    quote, which makes "can this level answer it" depend on the delivery, as in the real run.
    """

    def __init__(self, ledger, written: dict[str, list[dict]]):
        self.ledger = ledger
        self.written = written  # page id -> the questions the "writer" returns
        self.calls: list[dict] = []
        self.soft_stop = None

    def reachable(self) -> bool:
        return True

    def count_tokens(self, model: str, text: str) -> int:
        return len(text) // CHARS_PER_TOKEN + 7

    def call(self, *, step, unit, model, system, content, schema, effort, max_tokens, input_tokens) -> Reply:
        text = " ".join(block["text"] for block in content)
        self.calls.append({"step": step, "unit": unit, "model": model, "effort": effort,
                           "cached": [bool(block.get("cache_control")) for block in content]})
        usage = dict(USAGE, input_tokens=len(text) // CHARS_PER_TOKEN)
        reply = Reply(OUTCOME_OK, usage=usage, cost_usd=0.001, latency_s=0.01, model=model, stop_reason=STOP_END_TURN)
        if step == questions.STEP:
            reply.data = {"questions": self.written[unit]}
        elif step.startswith(reader.STEP):
            reply.data = self._extract(text)
        elif step == judge.STEP:
            items = json.loads(text[text.index("["):])
            reply.data = {"verdicts": [{"id": item["id"], "verdict": grading.CORRECT if item["reference"] in
                                        item["answer"] else grading.INCORRECT} for item in items]}
        else:
            reply.data = self._answer(text, step)
        return reply

    def _question_in(self, text: str) -> dict | None:
        asked = text.rsplit(QUESTION_MARK, 1)[-1].strip()
        return next((q for qs in self.written.values() for q in qs if q["question"] == asked), None)

    def _extract(self, text: str) -> dict:
        question = self._question_in(text)
        page = text.split(QUESTION_MARK)[0]
        found = bool(question and question["quote"] and question["quote"] in page)
        snippets = [{"text": question["quote"], "offset": 0}] if found else []
        return {"answer": question["reference"] if found else "", "not_in_content": not found,
                "relevance": "high" if found else "none", "snippets": snippets + [
                    {"text": INVENTED_SNIPPET, "offset": 5}], "code_blocks": []}

    def _answer(self, text: str, step: str) -> dict:
        question = self._question_in(text)
        delivery = text.split(QUESTION_MARK)[0]
        if question and question["quote"] and question["quote"] in delivery:
            return {"status": answers.STATUS_ANSWERED, "answer": f"It is {question['reference']}."}
        minimal = step.startswith(answers.STEP + ":") and step.split(":")[1] in (*answers.MINIMAL_LEVELS,
                                                                                    answers.LEVEL_EXTRACT_SONNET)
        if minimal and question and question["quote"]:
            return {"status": answers.STATUS_NEED_MORE, "answer": ""}
        return {"status": answers.STATUS_NOT_IN_CONTENT, "answer": ""}
