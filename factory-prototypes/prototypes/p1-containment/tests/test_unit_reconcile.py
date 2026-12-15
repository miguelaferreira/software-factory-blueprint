"""G12 reconciliation against the provider's usage report (fake provider)."""

import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from factory import events as ev
from factory import reconcile

pytestmark = pytest.mark.unit

MODEL = "claude-sonnet-5-5"
KEY_ID = "apikey_factory"
OTHER_KEY_ID = "apikey_someone_else"
ADMIN_KEY = "test-admin-key"
KEY_NAME = "factory-blueprint"
T0 = 1_797_300_000.0  # on a minute boundary
CALL = {"input_tokens": 2, "output_tokens": 100, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 300}


def provider_row(**overrides) -> dict:
    row = {"model": MODEL, "api_key_id": KEY_ID, "uncached_input_tokens": 2, "output_tokens": 100,
           "cache_read_input_tokens": 1000, "cache_creation": {"ephemeral_5m_input_tokens": 300,
                                                               "ephemeral_1h_input_tokens": 0}}
    return dict(row, **overrides)


class FakeUsageReport:
    """Serves two pages of one-minute buckets and records the queries it got."""

    def __init__(self, pages: list[list[dict]]):
        self.pages, self.queries, self.keys = pages, [], []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                parts = urllib.parse.urlsplit(self.path)
                query = urllib.parse.parse_qs(parts.query)
                if parts.path == reconcile.KEYS_PATH:
                    return self.reply({"data": [{"id": OTHER_KEY_ID, "name": "other"},
                                                {"id": KEY_ID, "name": KEY_NAME}], "has_more": False})
                fake.queries.append(query)
                fake.keys.append(self.headers.get("x-api-key"))
                index = int(query.get("page", ["0"])[0])
                body = {"data": [{"starting_at": "x", "ending_at": "y", "results": fake.pages[index]}],
                        "has_more": index + 1 < len(fake.pages), "next_page": str(index + 1)}
                self.reply(body)

            def reply(self, body):
                data = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"


def write_ledger(path, timestamps):
    lines = [json.dumps({"kind": ev.KIND_MODEL_CALL, "ts": ts, "data": {"model": MODEL, "usage": CALL}})
             for ts in timestamps]
    path.write_text("\n".join(lines) + "\n")
    return path


def test_matching_figures_reconcile_to_zero_across_pages(tmp_path):
    fake = FakeUsageReport([[provider_row()], [provider_row()]])
    sessions = reconcile.gateway_sessions([write_ledger(tmp_path / "s.jsonl", [T0 + 10, T0 + 70])])
    record = reconcile.reconcile(sessions, reconcile.ProviderUsage(ADMIN_KEY, fake.url, KEY_ID))
    diff = record["overall_by_model"][MODEL]
    assert {k: v["relative_diff"] for k, v in diff.items()} == dict.fromkeys(reconcile.TOKEN_TYPES, 0.0)
    assert len(fake.queries) == 2 and fake.keys == [ADMIN_KEY, ADMIN_KEY]
    assert fake.queries[0]["api_key_ids[]"] == [KEY_ID] and fake.queries[0]["bucket_width"] == [reconcile.BUCKET]


def test_a_gateway_undercount_shows_as_a_negative_difference(tmp_path):
    fake = FakeUsageReport([[provider_row(output_tokens=150)]])
    sessions = reconcile.gateway_sessions([write_ledger(tmp_path / "s.jsonl", [T0 + 10])])
    record = reconcile.reconcile(sessions, reconcile.ProviderUsage(ADMIN_KEY, fake.url, KEY_ID))
    output = record["overall_by_model"][MODEL]["output_tokens"]
    assert (output["diff"], output["relative_diff"]) == (-50, round(-50 / 150, 4))


def test_without_a_key_filter_the_record_says_other_traffic_may_count(tmp_path):
    fake = FakeUsageReport([[provider_row(), provider_row(api_key_id=OTHER_KEY_ID)]])
    sessions = reconcile.gateway_sessions([write_ledger(tmp_path / "s.jsonl", [T0 + 10])])
    record = reconcile.reconcile(sessions, reconcile.ProviderUsage(ADMIN_KEY, fake.url))
    assert record["caveat"] and record["sessions"][0]["provider_api_keys_seen"] == [KEY_ID, OTHER_KEY_ID]
    assert "api_key_ids[]" not in fake.queries[0]


def test_neighbouring_session_windows_never_overlap(tmp_path):
    a = write_ledger(tmp_path / "a.jsonl", [T0 + 10, T0 + 50])
    b = write_ledger(tmp_path / "b.jsonl", [T0 + 170])
    first, second = reconcile.gateway_sessions([a, b])
    assert first.window[1] <= second.window[0]
    assert first.window[0] == T0 - reconcile.WINDOW_PAD_S


def test_a_key_name_resolves_to_its_id():
    fake = FakeUsageReport([[]])
    provider = reconcile.ProviderUsage(ADMIN_KEY, fake.url)
    assert provider.key_id_for_name(KEY_NAME) == KEY_ID
    with pytest.raises(LookupError, match="other"):
        provider.key_id_for_name("missing")
