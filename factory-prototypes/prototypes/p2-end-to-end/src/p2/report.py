"""P2-M1 to P2-M10 from what the runs left on disk (0171). No model call. `python -m p2.report` prints; FACTORY_RECORD=1 signs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from statistics import mean

from adapters.agent.claude_code.adapter import ClaudeCodeAgent
from factory import manifest
from factory.measure import write_record
from factory.monitor import DEFAULT_THRESHOLD
from p2 import experiment as ex, judge, recorder, repos, router as routing, specs, stats, workers as w
from p2.router import T2, T3
from p2.session import RUNTIMES
from p2.stats import FEWEST_TASKS, NOT_MEASURED, accepted, by, interval

ROOT = Path(__file__).resolve().parents[4]
MEASUREMENTS = ROOT / "docs" / "measurements" / "p2-end-to-end"
RECORD_ENV = "FACTORY_RECORD"
FACTORS = (1.0, 1.5, 2.0)
BUILDS = w.WITH_HELD_OUT
READ_TOOLS = frozenset({"Read"})


class DirtyTree(RuntimeError):
    """A signed record comes from a clean tree."""


def m1(rows: list[dict], gaps: list[dict]) -> dict:
    part = [r for r in rows if r["part"] == ex.PART_B]
    merged = {r["task"] for r in part if r["outcome"] == w.MERGED}
    ends = {spec: all(t.id in merged for t in specs.plan(specs.load(spec))) for spec in specs.ORDER}
    return {"specs": len(ends), "to_last_merge": sum(ends.values()), "per_spec": ends, "tries": len(part),
            "human_steps_between_approval_and_merge": len([g for g in gaps if g["part"] == ex.PART_B]) + sum(not e for e in ends.values()),
            "tries_z1_ended_or_lost": [{"try": r["try"], "outcome": r["outcome"], "reason": r["reason"], "spent_usd": r["spent_usd"]} for r in rows if r["outcome"] in (*ex.TO_DO, w.NOT_JUDGED)],
            "gate_runner_errors": [{"try": r["try"], "outcome": r["outcome"], "errors": r["gate_errors"]} for r in rows if r.get("gate_errors")],
            "contained": [{"try": r["try"], "reason": r["reason"]} for r in rows if r["outcome"] == w.CONTAINED],
            "other_runtime": {r["task"]: r["outcome"] for r in rows if r["part"] == ex.PART_B_OTHER}} if part else {"value": NOT_MEASURED}


def m2(rows: list[dict]) -> dict:
    """Judged against the whole tree a change is refused when the tree has any finding; against the base, when it adds one."""
    judged = [(r, g) for r in rows for g in r.get("gates", []) if g["gate"] == "G1" and g["findings_in_tree"] | g["old_findings"] | (g["result"] == "fail")]
    honest = [r for r in rows if accepted(r)]
    whole = [r for r in honest if any(g["gate"] == "G1" and g["findings_in_tree"] for g in r["gates"])]
    codes: dict[str, int] = {}
    for row, gate in judged:
        for code in gate["codes"]:
            codes[code] = codes.get(code, 0) + 1
    return {"accepted_changes": len(honest), "of_them_refused_by_a_whole_tree_g1": len(whole), "of_them_refused_against_the_base": 0,
            "tries_refused_by_g1_against_the_base": sum(g["result"] == "fail" for _, g in judged), "codes": codes,
            "old_findings_not_held_against_a_change": sorted({g["old_findings"] for _, g in judged})}


def m3(singles: list[dict]) -> dict:
    table = {}
    for (kind, repository, tier), group in sorted(by(singles, "type", "repository", "tier").items()):
        table[f"{kind}/{repository}/{tier}"] = {"tries": len(group), "tasks": len(by(group, "task")), "usd_mean": round(mean(r["spent_usd"] for r in group), 4),
                                               "usd_each": [round(r["spent_usd"], 4) for r in group], "calls_mean": round(mean(len(r["calls"]) for r in group), 1),
                                               "tokens_mean": stats.tokens(group), "cache_hit": round(stats.cache_hit(group), 4)}
    both = [r for r in singles if r["task"] in {t for t, g in by(singles, "task").items() if {x["tier"] for x in g} >= {T2, T3}}]
    return {"by_type_size_tier": table, "usd_per_try": {tier: interval([r for r in singles if r["tier"] == tier], lambda g: mean(r["spent_usd"] for r in g)) for tier in (T2, T3)},
            "ratio_t3_to_t2": interval(both, lambda g: stats.ratio(g, T3, T2)), "sigma_log": interval(singles, stats.sigma),
            "small_model_usd": round(sum(c["usd"] for r in singles for c in r["calls"] if c["model"] == routing.SMALL_MODEL), 4)}


def m4(singles: list[dict], retries: list[dict], part_b: list[dict]) -> dict:
    found: dict = {"first_try_acceptance": {}, "usd_per_accepted": {}, "by_type": {}}
    for tier in (T2, T3):
        mine = [r for r in singles if r["tier"] == tier]
        found["first_try_acceptance"][tier] = interval(mine, stats.rate)
        found["usd_per_accepted"][tier] = interval(mine, stats.cost_per_accepted)
    for (kind, tier), group in sorted(by(singles, "type", "tier").items()):
        good = sum(map(accepted, group))
        found["by_type"][f"{kind}/{tier}"] = {"tries": len(group), "accepted": good, "tasks": len(by(group, "task")),
                                             "usd_per_accepted": round(stats.cost_per_accepted(group), 4) if good else NOT_MEASURED}
    both = {t for t, g in by(singles, "task").items() if {r["tier"] for r in g} >= {T2, T3}}
    pool = [r for r in singles if r["task"] in both] + retries
    tags = [r | {"retry": r["part"] == ex.PART_PAIRS} for r in pool]
    retried = {tier: len(by([r for r in retries if r["tier"] == tier], "task")) for tier in (T2, T3)}
    found["retried_tasks"] = retried
    for name in ("start_low_usd_per_accepted", "start_high_usd_per_accepted", "break_even_acceptance", "acceptance_low"):
        if name != "acceptance_low" and name != "start_high_usd_per_accepted" and retried[T3] < FEWEST_TASKS:
            found[f"escalation_{name}"] = {"value": NOT_MEASURED, "tasks": retried[T3], "why": "too few tasks were retried on the stronger model"}
            continue
        found[f"escalation_{name}"] = interval(tags, lambda g, name=name: stats.escalated([r for r in g if not r["retry"]], [r for r in g if r["retry"]], T2, T3)[name])
    found["retries"] = {tier: {"pairs": len(g := [r for r in retries if r["tier"] == tier]), "repaired": sum(map(accepted, g)),
                               "repair_rate": interval(g, stats.rate), "usd_per_repair": interval(g, stats.cost_per_accepted)} for tier in (T2, T3)}
    found["part_b_usd_per_merged_change"] = interval(part_b, stats.cost_per_accepted) if part_b else {"value": NOT_MEASURED}
    return found


def m5(singles: list[dict], part_b: list[dict], forecasts: dict[str, float]) -> dict:
    found: dict = {"budget_replay": stats.replayed_budget(singles), "cut_by_the_real_budget": sum(r["reason"] == routing.OUT_OF_BUDGET for r in singles + part_b),
                   "warned_at_80_per_cent": sum(r.get("warned", False) for r in singles + part_b)}
    if not part_b or not forecasts:
        return found | {"pause_rule": NOT_MEASURED, "forecast_error": NOT_MEASURED}
    replay = {str(f): stats.pauses(part_b, ex.plan_rows(), forecasts, f) for f in FACTORS}
    return found | {"pause_rule": {f: {"specs": len(each), "paused": sum(p["paused"] for p in each), "overran": sum(p["overran"] for p in each),
                                       "overran_and_paused": sum(p["paused"] and p["overran"] for p in each), "each": each} for f, each in replay.items()},
                    "forecast_error": {p["spec"]: {"forecast_usd": p["forecast_usd"], "spent_usd": p["spent_usd"], "ratio": round(p["spent_usd"] / p["forecast_usd"], 3)} for p in replay["1.0"]}}


def m6(rows: list[dict]) -> dict:
    """Where the minutes go. A gate's wait is for the one gate run at a time that a remote allows."""
    ran = [r for r in rows if r.get("gates")]
    if not ran:
        return {"value": NOT_MEASURED}
    minutes = [r["cell_s"] / 60 for r in ran]
    gates = {g: [x["s"] for r in ran for x in r["gates"] if x["gate"] == g] for g in ("G0", "G1", "G2", "G3")}
    mutants = [x["mutation"] for r in ran for x in r["gates"] if x["mutation"]]
    waits, work = [r["gate_began"] - r["gate_asked"] for r in ran], [r["gate_ended"] - r["gate_began"] for r in ran]
    whole = sum(r["cell_s"] for r in ran) + sum(waits) + sum(work)
    return {"cell_minutes": {"median": round(stats.quantile(minutes, .5), 1), "p80": round(stats.quantile(minutes, .8), 1), "p95": round(stats.quantile(minutes, .95), 1), "max": round(max(minutes), 1)},
            "model_share_of_cell": round(sum(c["ended"] - c["started"] for r in ran for c in r["calls"]) / sum(r["cell_s"] for r in ran), 3),
            "gate_s": {g: {"median": round(stats.quantile(v, .5), 1), "p95": round(stats.quantile(v, .95), 1)} for g, v in gates.items() if v},
            "gates_share": round(sum(work) / whole, 3), "waiting_share": round(sum(waits) / whole, 3),
            "mutants": {k: sum(m.get(k, 0) for m in mutants if isinstance(m.get(k, 0), (int, float))) for k in sorted({k for m in mutants for k in m} - {"score", "threshold", "mutable_share"})}}


def m7(singles: list[dict], recordings: Path = recorder.RECORDINGS) -> dict:
    """Acceptance by the largest context of a try, in thirds, and how often content that was read is sent again (G40)."""
    if len(singles) < 3:
        return {"value": NOT_MEASURED}
    ordered = sorted(singles, key=stats.context)
    size = len(ordered) / 3
    thirds = [ordered[round(i * size):round((i + 1) * size)] for i in range(3)]
    turns = []
    for row in singles:
        path = recordings / row["try"] / recorder.TRY_FILE
        if path.is_file():
            whole = json.loads(path.read_text(errors="surrogatepass"))
            order = {c["call"]: n for n, c in enumerate(whole["calls"], 1)}
            turns += stats.carried(len(order), [order[t["call"]] for t in whole["tools"] if t["name"] in READ_TOOLS])
    return {"thirds": [{"context_tokens": [stats.context(g[0]), stats.context(g[-1])], "tries": len(g), "tasks": len(by(g, "task")), "acceptance": round(stats.rate(g), 3)} for g in thirds],
            "note": "tries are not drawn into a context size: hard tasks fill it, so this shows together, not because",
            "calls_that_carry_a_file_read": {"reads": len(turns), "median": stats.quantile(turns, .5), "p80": stats.quantile(turns, .8)} if turns else NOT_MEASURED}


def m8(rows: list[dict], gaps: list[dict]) -> dict:
    clauses = {t.id: len(t.clauses) for t in specs.all_tasks()}
    singles = [r | {"clauses": clauses[r["task"]]} for r in rows if r["part"] == ex.PART_A]
    asked = by(gaps, "task")
    return {"acceptance_by_clauses": {str(n): {"tries": len(g), "tasks": len(by(g, "task")), "acceptance": round(stats.rate(g), 3) if len(by(g, "task")) >= FEWEST_TASKS else NOT_MEASURED}
                                      for n, g in sorted(by(singles, "clauses").items())},
            "gap_questions": len(gaps), "most_for_one_task": max(map(len, asked.values()), default=0), "tasks_that_asked": sorted(asked), "asked": gaps}


def m9(rows: list[dict], judgements: list[dict]) -> dict:
    builds = [r for r in rows if accepted(r) and r["type"] in BUILDS and "passed" in r.get("held_out", {})]
    wrong = [r | {"wrong": bool(r["held_out"]["failed"])} for r in builds]
    by_try = {r["try"]: r for r in rows}
    return {"accepted_builds_judged": len(builds), "wrong_by_held_out": interval(wrong, lambda g: mean(r["wrong"] for r in g)),
            "which": [{"try": r["try"], "tier": r["tier"], "failed": r["held_out"]["failed"], "of": len(r["held_out"]["failed"]) + len(r["held_out"]["passed"])} for r in wrong if r["wrong"]],
            "not_judged": [r["try"] for r in rows if accepted(r) and r["type"] in BUILDS and "passed" not in r.get("held_out", {})],
            "operator": {a: sum(j["answer"] == a for j in judgements) for a in judge.ANSWERS.values()} if judgements else NOT_MEASURED,
            "operator_each": [j | {"tier": by_try[j["try"]]["tier"], "held_out_failed": by_try[j["try"]].get("held_out", {}).get("failed", [])} for j in judgements if j["try"] in by_try]}


def m10(rows: list[dict], index: list[dict], recordings: Path = recorder.RECORDINGS) -> dict:
    """Whether the recordings are whole, and whether a pattern check can run again from the files alone."""
    ran = [r for r in rows if r["outcome"] != w.NOT_STARTED]  # an interrupted try was recorded as far as it went
    replayed = agree = 0
    for entry in index:
        path = recordings / entry["try"] / recorder.TRY_FILE
        if path.is_file():
            whole, replayed = json.loads(path.read_text(errors="surrogatepass")), replayed + 1
            seen = [t["input"].get("command", "") for t in whole["tools"] if t["name"] == "Bash" and isinstance(t["input"], dict)]
            agree += seen == whole["shell_commands"] and whole["issued"].get("spec_sha256", "") == specs.load(whole["issued"]["spec"]).sha256
    return {"tries": len(ran), "recorded": len(index), "whole": sum(i["whole"] for i in index), "calls": sum(i["calls"] for i in index), "bytes": sum(i["bytes"] for i in index),
            "credentials_found": sum(i["credentials_removed"] for i in index), "read_back_from_files_alone": replayed, "of_them_consistent": agree}


def everything() -> dict[str, dict]:
    rows = [r for r in ex.rows(ex.RUN)]
    pilot = [r for r in ex.rows(ex.PILOT)]
    # What Z1 ended or could not judge for reasons of its own was neither accepted nor refused: its dollars are in the spend alone.
    started = judged = [r for r in rows if r["outcome"] not in (*ex.TO_DO, w.NOT_JUDGED)]
    singles, retries, part_b = ([r for r in judged if r["part"] == part] for part in (ex.PART_A, ex.PART_PAIRS, ex.PART_B))
    gaps = [{"task": r["task"], "try": r["try"], "tier": r["tier"], "part": r["part"], **r["gap"]} for r in rows if r.get("gap")]
    judgements = json.loads(judge.FILE.read_text()) if judge.FILE.is_file() else []
    forecasts = json.loads(ex.FORECAST_FILE.read_text())["usd"] if ex.FORECAST_FILE.is_file() else {}
    if not singles:
        nothing = {"value": NOT_MEASURED, "why": "the full run has not run"}
        found = {f"m{n}": nothing for n in range(1, 11)}
    else:
        found = {"m1": m1(rows, gaps), "m2": m2(started), "m3": m3(singles), "m4": m4(singles, retries, part_b), "m5": m5(singles, part_b, forecasts),
                 "m6": m6(started), "m7": m7(singles), "m8": m8(started, gaps), "m9": m9(started, judgements), "m10": m10(rows + pilot, ex.index_of(ex.RUN) + ex.index_of(ex.PILOT))}
    again = json.loads(ex.PILOT_FILE.read_text()).get("judged_again", []) if ex.PILOT_FILE.is_file() else []
    keep = ("try", "part", "task", "type", "repository", "tier", "repeat", "n", "outcome", "reason", "spent_usd", "cell_s", "turns", "started")
    return found | {"spend": {"usd": round(ex.spent(), 4), "pilot_usd": round(ex.spent((ex.PILOT,)), 4), "cap_usd": ex.CAP_USD,
                              "usd_by_outcome": {o: round(sum(r["spent_usd"] for r in g), 4) for o, g in sorted(by(pilot + rows, "outcome").items())} if rows or pilot else {}},
                    "every-try": {"tries": [{k: r.get(k) for k in keep} | {"calls": len(r.get("calls", [])), "context": stats.context(r) if r.get("calls") else 0} for r in pilot + rows], "pilot_judged_again": again}}


def conditions() -> dict:
    pilot = json.loads(ex.PILOT_FILE.read_text()) if ex.PILOT_FILE.is_file() else {}
    return {"prototype": "p2", "machine": manifest.machine_class(), "agent": ClaudeCodeAgent.name, "agent_version": ClaudeCodeAgent().version(), "models": routing.MODELS,
            "small_model": routing.SMALL_MODEL, "effort": routing.EFFORT, "max_output_tokens": routing.MAX_OUTPUT_TOKENS, "prices_checked": "2026-12-22", "budgets_usd": routing.BUDGET_USD, "slots": 2, "monitor_threshold": DEFAULT_THRESHOLD,
            "repositories": {name: repos.repository(name).sha256 for name in (repos.MARKDOWN, repos.NOTES)}, "frozen_after_pilot": pilot.get("frozen", {}),
            "interval": {"level": stats.LEVEL, "resamples": stats.RESAMPLES, "seed": stats.SEED, "unit": "task"}, "builds": sorted(BUILDS), "only_t2": sorted(ex.ONLY_T2),
            "commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()}


def clean() -> bool:
    """Whether the code is what the commit says. Records written a moment ago do not count: `make p2` writes several."""
    return not subprocess.run(["git", "status", "--porcelain", "--", ".", ":(exclude)docs/measurements"], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def write(found: dict[str, dict], given: dict) -> list[Path]:
    """One signed record per measurement. Refused from a dirty tree: the commit a record names would not say what made it."""
    if not clean():
        raise DirtyTree("commit first: a record names the commit that made it")
    key, paths = manifest.OperatorKey(ROOT / ".factory" / "keys").ensure(), []
    for name, metrics in found.items():
        record = {"measurement": f"P2-{name}", "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "conditions": given, "metrics": metrics,
                  "operator_key": {"fingerprint": key.fingerprint(), "public_key": key.public.read_text().strip()}}
        path = write_record(MEASUREMENTS, name, record)
        signed, signature = manifest.write_signed(record, repos.STATE / "manifests" / f"{path.stem}.json", key)
        (MEASUREMENTS / f"{path.stem}.manifest.json").write_text(signed.read_text())
        (MEASUREMENTS / f"{path.stem}.manifest.json.sig").write_text(signature.read_text())
        paths.append(path)
    return paths


def record_if_asked(found: dict[str, dict], runtime: str) -> bool:
    """For the free checks: a signed record when asked for and the tree is clean; says so when it is not."""
    if os.environ.get(RECORD_ENV) != "1":
        return False
    if not clean():
        print("no record written: the tree is not clean")
        return False
    info = RUNTIMES[runtime]().info()
    write(found, conditions() | {"sandbox_runtime": {**info.details, "name": info.name, "version": info.version}})
    return True


def main() -> int:
    found = everything()
    if os.environ.get(RECORD_ENV) == "1":
        write(found, conditions())
        (MEASUREMENTS / "recordings-index.json").write_text(json.dumps(ex.index_of(ex.PILOT) + ex.index_of(ex.RUN), indent=1))
    print(json.dumps(found, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
