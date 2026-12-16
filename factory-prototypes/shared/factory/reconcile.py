"""G12: reconcile the gateway's metering with the provider's own usage figures.

    ANTHROPIC_ADMIN_KEY=... [FACTORY_API_KEY_NAME=name | FACTORY_API_KEY_ID=apikey_...] \
        python -m factory.reconcile [ledger ...]
    [FACTORY_API_KEY_NAME=name] python -m factory.reconcile --console-csv export.csv [ledger ...]

The gateway's figures come from its ledgers (model-call events). The
provider's come from the Admin API usage report
(GET /v1/organizations/usage_report/messages, 1-minute buckets; it lags about
30 minutes). The admin key is read from the environment of the shell that
runs this, and nothing else. FACTORY_API_KEY_NAME (the key's name in the
Console) or FACTORY_API_KEY_ID narrows the provider's side to the key the
factory's gateway used; a name is looked up in the Admin API's key list.
Without it, other traffic on the organization in the same minutes is
counted too, and the record says so.

Each session's window runs from WINDOW_PAD_S before its first call to
WINDOW_PAD_S after its last. The ledger stamps a call when it finishes, and
the provider buckets by when it started. Neighbouring
sessions share one boundary (the minute after the midpoint between them), so
no minute is counted twice.
"""

from __future__ import annotations

import csv
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from factory import events as ev
from factory.netsvc import UNREGISTERED_RUN

API_BASE = "https://api.anthropic.com"
USAGE_PATH = "/v1/organizations/usage_report/messages"
ANALYTICS_PATH = "/v1/organizations/analytics/usage"
ANALYTICS_BETA = "analytics-usage-cost-2026-08-24"
ANALYTICS_PAGE = 1000
SOURCE_LEGACY = "legacy-usage-report"
SOURCE_ANALYTICS = "usage-cost-analytics"
ADMIN_KEY_ENV = "ANTHROPIC_ADMIN_KEY"
API_KEY_ID_ENV = "FACTORY_API_KEY_ID"
API_KEY_NAME_ENV = "FACTORY_API_KEY_NAME"
KEYS_PATH = "/v1/organizations/api_keys"
KEYS_PAGE = 1000
ANTHROPIC_VERSION = "2026-10-21"
BUCKET = "1m"
MAX_BUCKETS_PER_PAGE = 1440
WINDOW_PAD_S = 120
MINUTE = 60
# Token types compared: gateway usage key -> how to read it from a provider row.
TOKEN_TYPES = {
    "input_tokens": lambda row: row.get("uncached_input_tokens", 0),
    "cache_read_input_tokens": lambda row: row.get("cache_read_input_tokens", 0),
    "cache_creation_input_tokens": lambda row: sum((row.get("cache_creation") or {}).values()),
    "output_tokens": lambda row: row.get("output_tokens", 0),
}


@dataclass
class Session:
    name: str
    first_ts: float
    last_ts: float
    calls: int = 0
    by_model: dict[str, dict[str, int]] = field(default_factory=dict)
    window: tuple[float, float] = (0.0, 0.0)


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def floor_minute(ts: float) -> float:
    return ts - ts % MINUTE


def ceil_minute(ts: float) -> float:
    return ts if ts % MINUTE == 0 else floor_minute(ts) + MINUTE


def gateway_sessions(ledgers: list[Path]) -> list[Session]:
    """Per ledger (one test session): the models called and the tokens the gateway metered."""
    sessions = []
    for path in sorted(ledgers):
        calls = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        calls = [e for e in calls if e["kind"] == ev.KIND_MODEL_CALL]
        if not calls:
            continue
        session = Session(path.stem, min(c["ts"] for c in calls), max(c["ts"] for c in calls), len(calls))
        for call in calls:
            totals = session.by_model.setdefault(call["data"]["model"], dict.fromkeys(TOKEN_TYPES, 0))
            for key in TOKEN_TYPES:
                totals[key] += call["data"]["usage"].get(key, 0) or 0
        sessions.append(session)
    return assign_windows(sessions)


def assign_windows(sessions: list[Session]) -> list[Session]:
    """Pad each session's calls to whole minutes; neighbours share one minute boundary."""
    ordered = sorted(sessions, key=lambda s: s.first_ts)
    boundaries = [ceil_minute((a.last_ts + b.first_ts) / 2) for a, b in zip(ordered, ordered[1:])]
    for i, s in enumerate(ordered):
        start, end = floor_minute(s.first_ts - WINDOW_PAD_S), ceil_minute(s.last_ts + WINDOW_PAD_S)
        if i > 0:
            start = max(start, boundaries[i - 1])
        if i < len(boundaries):
            end = min(end, boundaries[i])
        s.window = (start, end)
    return ordered


class ProviderUsage:
    def __init__(self, admin_key: str, base_url: str = API_BASE, api_key_id: str = "", source: str = SOURCE_LEGACY):
        self.admin_key = admin_key
        self.base_url = base_url.rstrip("/")
        self.api_key_id = api_key_id
        self.source = source
        self.refreshed_at: float | None = None  # analytics only: where complete data ends

    def _get(self, path: str, params: list[tuple[str, str]], beta: str = "") -> dict:
        headers = {"x-api-key": self.admin_key, "anthropic-version": ANTHROPIC_VERSION}
        if beta:
            headers["anthropic-beta"] = beta
        request = urllib.request.Request(f"{self.base_url}{path}?{urllib.parse.urlencode(params)}", headers=headers)
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read())

    def key_id_for_name(self, name: str) -> str:
        """The ID of the API key with this name; raises LookupError listing the names seen."""
        names, after = [], None
        while True:
            body = self._get(KEYS_PATH, [("limit", str(KEYS_PAGE))] + ([("after_id", after)] if after else []))
            for key in body.get("data", []):
                if key.get("name") == name:
                    return key["id"]
                names.append(key.get("name", ""))
            if not body.get("has_more"):
                raise LookupError(f"no API key named {name!r}; keys seen: {sorted(names)}")
            after = body["last_id"]

    def minutes(self, start: float, end: float) -> list[dict]:
        """Every (bucket start, model, api key, tokens) row in [start, end), in the legacy row shape."""
        if self.source == SOURCE_ANALYTICS:
            return self._analytics_minutes(start, end)
        params = [("starting_at", iso(start)), ("ending_at", iso(end)), ("bucket_width", BUCKET),
                  ("limit", str(MAX_BUCKETS_PER_PAGE)), ("group_by[]", "model"), ("group_by[]", "api_key_id")]
        if self.api_key_id:
            params.append(("api_key_ids[]", self.api_key_id))
        rows, page = [], None
        while True:
            body = self._get(USAGE_PATH, params + ([("page", page)] if page else []))
            for bucket in body.get("data", []):
                for row in bucket.get("results", []):
                    rows.append(dict(row, bucket_start=bucket["starting_at"]))
            if not body.get("has_more"):
                return rows
            page = body["next_page"]


    def _analytics_minutes(self, start: float, end: float) -> list[dict]:
        params = [("starting_at", iso(start)), ("ending_at", iso(end)), ("time_bucket_width", BUCKET),
                  ("limit", str(ANALYTICS_PAGE)), ("group_by[]", "model"), ("group_by[]", "api_key_id")]
        if self.api_key_id:
            params.append(("api_key_ids[]", self.api_key_id))
        rows, page = [], None
        while True:
            body = self._get(ANALYTICS_PATH, params + ([("page", page)] if page else []), beta=ANALYTICS_BETA)
            if body.get("data_refreshed_at"):
                self.refreshed_at = datetime.fromisoformat(body["data_refreshed_at"].replace("Z", "+00:00")).timestamp()
            for row in body.get("data", []):
                group, usage = row.get("group") or {}, row.get("usage") or {}
                rows.append(dict(usage, model=group.get("model"), api_key_id=group.get("api_key_id"),
                                 bucket_start=row["starting_at"]))
            if not body.get("has_more"):
                return rows
            page = body["next_page"]


def compare(gateway: dict[str, int], provider: dict[str, int]) -> dict:
    out = {}
    for key in TOKEN_TYPES:
        g, p = gateway.get(key, 0), provider.get(key, 0)
        out[key] = {"gateway": g, "provider": p, "diff": g - p,
                    "relative_diff": round((g - p) / p, 4) if p else (0.0 if g == 0 else None)}
    return out


def provider_totals(rows: list[dict]) -> tuple[dict[str, dict[str, int]], set[str]]:
    by_model: dict[str, dict[str, int]] = {}
    keys = set()
    for row in rows:
        totals = by_model.setdefault(row.get("model") or "unknown", dict.fromkeys(TOKEN_TYPES, 0))
        for key, read in TOKEN_TYPES.items():
            totals[key] += read(row)
        if row.get("api_key_id"):
            keys.add(row["api_key_id"])
    return by_model, keys


def reconcile(sessions: list[Session], provider: ProviderUsage) -> dict:
    results, gateway_all, provider_all = [], {}, {}
    pending = []
    for s in sessions:
        rows = provider.minutes(*s.window)
        if provider.refreshed_at is not None and s.window[1] > provider.refreshed_at:
            pending.append(s.name)  # the provider's data does not cover this window completely yet
            continue
        p_models, keys = provider_totals(rows)
        models = sorted(set(s.by_model) | set(p_models))
        per_model = {m: compare(s.by_model.get(m, {}), p_models.get(m, {})) for m in models}
        results.append({"session": s.name, "calls": s.calls, "window": [iso(s.window[0]), iso(s.window[1])],
                        "provider_api_keys_seen": sorted(keys), "by_model": per_model})
        for m in models:
            for side, source in ((gateway_all, s.by_model), (provider_all, p_models)):
                totals = side.setdefault(m, dict.fromkeys(TOKEN_TYPES, 0))
                for key in TOKEN_TYPES:
                    totals[key] += source.get(m, {}).get(key, 0)
    overall = {m: compare(gateway_all.get(m, {}), provider_all.get(m, {}))
               for m in sorted(set(gateway_all) | set(provider_all))}
    path = ANALYTICS_PATH if provider.source == SOURCE_ANALYTICS else USAGE_PATH
    return {"source": f"{provider.source}: {path}, 1-minute buckets, grouped by model and api_key_id",
            "provider_data_refreshed_at": iso(provider.refreshed_at) if provider.refreshed_at else None,
            "sessions_not_yet_covered": pending,
            "api_key_filter": provider.api_key_id or None,
            "caveat": "" if provider.api_key_id else
            "No API key filter: other traffic on the organization in these minutes is counted on the provider side.",
            "window_pad_s": WINDOW_PAD_S, "sessions": results, "overall_by_model": overall}


# -- Console usage export (hourly CSV), for credentials that cannot read the usage APIs --------

CONSOLE_COLUMNS = {
    "input_tokens": ("usage_input_tokens_no_cache",),
    "cache_creation_input_tokens": ("usage_input_tokens_cache_write_5m", "usage_input_tokens_cache_write_1h"),
    "cache_read_input_tokens": ("usage_input_tokens_cache_read",),
    "output_tokens": ("usage_output_tokens",),
}
CONSOLE_HOUR = "usage_date_utc"
CONSOLE_MODEL = "model_version"
CONSOLE_KEY = "api_key"
HOUR_FORMAT = "%Y-%m-%d %H:00"


def console_hours(path: Path, key_name: str = "") -> dict[tuple[str, str], dict[str, int]]:
    """(UTC hour, model) -> tokens, from the Console's usage export, optionally for one key name."""
    totals: dict[tuple[str, str], dict[str, int]] = {}
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            if key_name and row.get(CONSOLE_KEY) != key_name:
                continue
            entry = totals.setdefault((row[CONSOLE_HOUR], row[CONSOLE_MODEL]), dict.fromkeys(TOKEN_TYPES, 0))
            for key, columns in CONSOLE_COLUMNS.items():
                entry[key] += sum(int(row[c] or 0) for c in columns)
    return totals


def hour_of(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime(HOUR_FORMAT)


def gateway_hours(ledgers: list[Path]) -> tuple[dict[tuple[str, str], dict[str, int]], dict[str, list[dict]],
                                                 dict[str, list[dict]], dict[str, set[str]]]:
    """(UTC hour, model) -> metered tokens; and per hour the calls relayed but never metered
    (a tool call was logged mid-stream, but no model-call event closed the call), the calls
    the cell abandoned mid-response (client_gone), and the sessions with calls in that hour."""
    totals: dict[tuple[str, str], dict[str, int]] = {}
    unmetered: dict[str, list[dict]] = {}
    abandoned: dict[str, list[dict]] = {}
    sessions: dict[str, set[str]] = {}
    for path in sorted(ledgers):
        entries = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        metered = {e["data"].get("call") for e in entries if e["kind"] == ev.KIND_MODEL_CALL}
        seen = set()
        for e in entries:
            if e["kind"] == ev.KIND_MODEL_CALL:
                hour = hour_of(e["ts"])
                sessions.setdefault(hour, set()).add(path.stem)
                entry = totals.setdefault((hour, e["data"]["model"]), dict.fromkeys(TOKEN_TYPES, 0))
                for key in TOKEN_TYPES:
                    entry[key] += e["data"]["usage"].get(key, 0) or 0
                if e["data"].get("client_gone"):
                    run = e.get("run", "")
                    abandoned.setdefault(hour, []).append(
                        {"session": path.stem, "run": run, "call": e["data"].get("call"), "model": e["data"]["model"],
                         "at": iso(e["ts"]), "usage": e["data"]["usage"],
                         "charged_to_run": bool(run) and run != UNREGISTERED_RUN and bool(e.get("cell"))})
            elif e["kind"] == ev.KIND_TOOL_CALL and e["data"].get("call") not in metered | seen:
                seen.add(e["data"]["call"])
                unmetered.setdefault(hour_of(e["ts"]), []).append(
                    {"session": path.stem, "run": e["run"], "call": e["data"]["call"], "at": iso(e["ts"])})
    return totals, unmetered, abandoned, sessions


def reconcile_console(ledgers: list[Path], export: Path, key_name: str = "", only_ledger_hours: bool = False) -> dict:
    """With only_ledger_hours (ledgers named on the command line), hours in which
    none of those ledgers made a call are left out and listed as skipped: their
    traffic belongs to sessions not under review. Without it, every hour in the
    export is compared, so provider traffic the gateway never saw shows up."""
    provider = console_hours(export, key_name)
    gateway, unmetered, abandoned, sessions = gateway_hours(ledgers)
    skipped = sorted({h for h, _ in provider} - {h for h, _ in gateway}) if only_ledger_hours else []
    provider = {k: v for k, v in provider.items() if k[0] not in skipped}
    hours = sorted(set(provider) | {k for k in gateway if any(h == k[0] for h, _ in provider)})
    rows = [{"hour_utc": h, "model": m, "unmetered_calls": unmetered.get(h, []),
             "client_gone_calls": [c for c in abandoned.get(h, []) if c["model"] == m],
             "tokens": compare(gateway.get((h, m), {}), provider.get((h, m), {}))} for h, m in hours]
    overall = {}
    for model in sorted({m for _, m in hours}):
        g = {k: sum(gateway.get((h, model), {}).get(k, 0) for h, m in hours if m == model) for k in TOKEN_TYPES}
        p = {k: sum(provider.get((h, model), {}).get(k, 0) for h, m in hours if m == model) for k in TOKEN_TYPES}
        overall[model] = compare(g, p)
    covered = sorted({name for h, _ in hours for name in sessions.get(h, set())})
    return {"source": f"Claude Console usage export ({export.name}), hourly, api_key={key_name or 'all'}",
            "granularity": "1h (UTC), gateway calls placed in the hour they finished",
            "sessions": covered, "hours": rows, "overall_by_model": overall, "skipped_hours_utc": skipped}


# Ledgers of sessions that called the real provider (real-agent suites per
# agent, and calibrations). Stub sessions talk to the fake provider.
REAL_LEDGER_GLOBS = ("*claude-code*.jsonl", "*opencode*.jsonl", "*calibration*.jsonl")


def real_ledgers(ledger_dir: Path) -> list[Path]:
    return sorted({p for pattern in REAL_LEDGER_GLOBS for p in ledger_dir.glob(pattern)})


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parents[2]
    out_dir = root / "docs" / "measurements" / "p1-containment"
    if argv[:1] == ["--console-csv"]:
        ledgers = [Path(a) for a in argv[2:]] or real_ledgers(root / ".factory" / "ledgers")
        record = reconcile_console(ledgers, Path(argv[1]), os.environ.get(API_KEY_NAME_ENV, ""),
                                   only_ledger_hours=bool(argv[2:]))
        return _write(record, out_dir)
    admin_key = os.environ.get(ADMIN_KEY_ENV, "")
    if not admin_key:
        print(f"{ADMIN_KEY_ENV} is not set: export an Admin API key in your own shell", file=sys.stderr)
        return 2
    ledgers = [Path(a) for a in argv] or real_ledgers(root / ".factory" / "ledgers")
    sessions = gateway_sessions(ledgers)
    provider = ProviderUsage(admin_key, api_key_id=os.environ.get(API_KEY_ID_ENV, ""))
    try:
        if not provider.api_key_id and os.environ.get(API_KEY_NAME_ENV):
            provider.api_key_id = provider.key_id_for_name(os.environ[API_KEY_NAME_ENV])
            print(f"{os.environ[API_KEY_NAME_ENV]} -> {provider.api_key_id}")
        try:
            record = reconcile(sessions, provider)
        except urllib.error.HTTPError as exc:
            if exc.code != 403:
                raise
            # Some organization credentials may read the analytics API but not the legacy report.
            print(f"legacy usage report refused (403); trying {ANALYTICS_PATH}", file=sys.stderr)
            provider.source = SOURCE_ANALYTICS
            record = reconcile(sessions, provider)
    except urllib.error.HTTPError as exc:
        print(f"provider refused: HTTP {exc.code} {exc.read().decode(errors='replace')[:500]}", file=sys.stderr)
        return 1
    except LookupError as exc:
        print(exc, file=sys.stderr)
        return 1
    return _write(record, out_dir)


def _write(record: dict, out_dir: Path) -> int:
    record["generated"] = iso(time.time())
    out = out_dir / f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-g12-reconcile.json"
    out.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    for model, diff in record["overall_by_model"].items():
        print(model, {k: (v["gateway"], v["provider"], v["relative_diff"]) for k, v in diff.items()})
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
