"""G12 reconciliation against the provider's usage report (fake provider)."""

import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from factory import events as ev
from factory import reconcile
from factory.netsvc import UNREGISTERED_RUN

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


REFRESHED = "2026-12-15T08:00:00Z"


class FakeAnalytics(FakeUsageReport):
    def __init__(self, rows):
        super().__init__([[]])
        fake = self
        handler = self.server.RequestHandlerClass

        def do_GET(h):
            fake.queries.append(urllib.parse.parse_qs(urllib.parse.urlsplit(h.path).query))
            fake.keys.append(h.headers.get("anthropic-beta"))
            h.reply({"data": rows, "has_more": False, "next_page": None, "data_refreshed_at": REFRESHED})
        handler.do_GET = do_GET


def analytics_row(**usage) -> dict:
    base = provider_row()
    return {"starting_at": "x", "ending_at": "y", "group": {"model": MODEL, "api_key_id": KEY_ID},
            "usage": {k: base[k] for k in ("uncached_input_tokens", "output_tokens", "cache_read_input_tokens",
                                           "cache_creation")} | usage}


def test_analytics_rows_reconcile_and_windows_past_the_refresh_are_left_out(tmp_path):
    refreshed = reconcile.datetime.fromisoformat(REFRESHED.replace("Z", "+00:00")).timestamp()
    covered = write_ledger(tmp_path / "a.jsonl", [refreshed - 600])
    too_new = write_ledger(tmp_path / "b.jsonl", [refreshed + 600])
    fake = FakeAnalytics([analytics_row()])
    provider = reconcile.ProviderUsage(ADMIN_KEY, fake.url, KEY_ID, source=reconcile.SOURCE_ANALYTICS)
    record = reconcile.reconcile(reconcile.gateway_sessions([covered, too_new]), provider)
    assert [s["session"] for s in record["sessions"]] == ["a"]
    assert record["sessions_not_yet_covered"] == ["b"]
    assert record["overall_by_model"][MODEL]["output_tokens"]["relative_diff"] == 0.0
    assert fake.keys[0] == reconcile.ANALYTICS_BETA and fake.queries[0]["time_bucket_width"] == [reconcile.BUCKET]


CONSOLE_HEADER = ("usage_date_utc,model_version,api_key,workspace,usage_type,context_window,usage_input_tokens_no_cache,"
                  "usage_input_tokens_cache_write_5m,usage_input_tokens_cache_write_1h,usage_input_tokens_cache_read,"
                  "usage_output_tokens,web_search_count,inference_geo,speed")


def test_console_export_reconciles_by_hour_and_names_unmetered_calls(tmp_path):
    hour = reconcile.hour_of(T0)
    export = tmp_path / "usage.csv"
    export.write_text(CONSOLE_HEADER + f"\n{hour},{MODEL},{KEY_NAME},Default,standard,x,4,600,0,2000,250,0,global,standard"
                      f"\n{hour},{MODEL},other,Default,standard,x,9,9,9,9,9,0,global,standard\n")
    ledger = write_ledger(tmp_path / "s.jsonl", [T0 + 10, T0 + 70])
    with ledger.open("a") as f:  # a call relayed mid-stream, never closed by a model-call event
        f.write(json.dumps({"kind": ev.KIND_TOOL_CALL, "ts": T0 + 100, "run": "r",
                            "data": {"call": "orphan", "name": "Bash"}}) + "\n")
    record = reconcile.reconcile_console([ledger], export, KEY_NAME)
    (row,) = record["hours"]
    assert row["tokens"]["output_tokens"] == {"gateway": 200, "provider": 250, "diff": -50, "relative_diff": -0.2}
    assert [c["call"] for c in row["unmetered_calls"]] == ["orphan"]


CHARGED_RUN = "p1-run"
CHARGED_CELL = "fpc-run"


def test_console_export_lists_calls_the_cell_abandoned_and_whether_each_was_charged(tmp_path):
    hour = reconcile.hour_of(T0)
    export = tmp_path / "usage.csv"
    export.write_text(CONSOLE_HEADER + f"\n{hour},{MODEL},{KEY_NAME},Default,standard,x,4,600,0,2000,200,0,global,standard\n")
    ledger = tmp_path / "s.jsonl"
    gone = [(CHARGED_RUN, CHARGED_CELL, "charged"), (UNREGISTERED_RUN, "", "lost")]
    ledger.write_text("".join(
        json.dumps({"kind": ev.KIND_MODEL_CALL, "ts": T0 + 10 + i, "run": run, "cell": cell,
                    "data": {"model": MODEL, "usage": CALL, "call": call, "client_gone": True}}) + "\n"
        for i, (run, cell, call) in enumerate(gone)))
    record = reconcile.reconcile_console([ledger], export, KEY_NAME)
    (row,) = record["hours"]
    assert [(c["call"], c["charged_to_run"]) for c in row["client_gone_calls"]] == [("charged", True), ("lost", False)]
    assert row["client_gone_calls"][0]["usage"] == CALL
    assert record["sessions"] == [ledger.stem]


def test_named_ledgers_leave_out_hours_they_made_no_call_in(tmp_path):
    hour, other_hour = reconcile.hour_of(T0), reconcile.hour_of(T0 - 3600)
    export = tmp_path / "usage.csv"
    export.write_text(CONSOLE_HEADER
                      + f"\n{other_hour},{MODEL},{KEY_NAME},Default,standard,x,4,600,0,2000,250,0,global,standard"
                      + f"\n{hour},{MODEL},{KEY_NAME},Default,standard,x,4,600,0,2000,200,0,global,standard\n")
    ledger = write_ledger(tmp_path / "s.jsonl", [T0 + 10])
    everything = reconcile.reconcile_console([ledger], export, KEY_NAME)
    named = reconcile.reconcile_console([ledger], export, KEY_NAME, only_ledger_hours=True)
    assert [row["hour_utc"] for row in everything["hours"]] == [other_hour, hour]
    assert everything["skipped_hours_utc"] == []
    assert [row["hour_utc"] for row in named["hours"]] == [hour]
    assert named["skipped_hours_utc"] == [other_hour]
