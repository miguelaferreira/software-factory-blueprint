"""The pilot's projection (record `p10-metered-calls-from-a-host-process`, point 7).

Each step's cost in the pilot, per pilot page, times the pages the full plan has for that step. Printed with its
breakdown, so a projection over the cap comes with what to cut.
"""

from __future__ import annotations

from p10 import answers, budget, corpus

FILE = "projection.json"
STEP_JUDGE = "judge"
REPEAT_STEPS = ("answer:R1", "answer:R2", "answer:R3", "answer-second:R2", "answer-second:R3",
                "reader:claude-haiku-5-5")
REPEAT_EXTRA_RUNS = 2
CUTS = ("ask a page's questions in one call at R0, RM and R1 (adds the caveat of record "
        "p10-questions-answers-and-grading, point 3)",
        "raw-HTML subsample from 30 pages to 15",
        "Sonnet reader from 100 questions to 50",
        "repeats from two extra runs to one")


def page_of(unit: str) -> str:
    return unit.split("#")[0].split("|")[0]


def projection(call_events: list[dict], plan, spent_usd: float, other_inert: bool = False) -> dict:
    pilot = set(plan.subsets[corpus.PURPOSE_PILOT])
    raw = set(plan.subsets[corpus.PURPOSE_RAW])
    planned_pages = len(plan.subsets[corpus.PURPOSE_QUESTIONS])
    steps: dict[str, dict] = {}
    for event in call_events:
        data = event["data"]
        if page_of(data["unit"]) not in pilot and data["step"] != STEP_JUDGE:
            continue
        row = steps.setdefault(data["step"], {"calls": 0, "pilot_usd": 0.0})
        row["calls"] += 1
        row["pilot_usd"] += data.get("cost_usd") or 0.0
    total = 0.0
    repeats = 0.0
    for step, row in sorted(steps.items()):
        is_raw = step.endswith(f":{answers.LEVEL_RAW}")
        pilot_pages = len(pilot & raw) if is_raw else len(pilot)
        full_pages = len(raw) if is_raw else planned_pages
        per_page = row["pilot_usd"] / pilot_pages if pilot_pages else 0.0
        row.update(pilot_pages=pilot_pages, planned_pages=full_pages, per_page_usd=round(per_page, 5),
                   projected_usd=round(per_page * full_pages, 4), pilot_usd=round(row["pilot_usd"], 4))
        total += per_page * full_pages
        if step in REPEAT_STEPS:
            repeats += per_page * len(plan.subsets[corpus.PURPOSE_REPEATS]) * REPEAT_EXTRA_RUNS
    judge_per_page = steps.get(STEP_JUDGE, {}).get("per_page_usd", 0.0)
    repeats += judge_per_page * len(plan.subsets[corpus.PURPOSE_REPEATS]) * REPEAT_EXTRA_RUNS * 3 / 5
    total += repeats
    return {"steps": steps, "repeats_usd": round(repeats, 4), "total_usd": round(total, 4),
            "pilot_spent_usd": round(spent_usd, 4), "cap_usd": budget.HARD_CAP_USD,
            "within_cap": total <= budget.HARD_CAP_USD, "other_inert": other_inert,
            "cuts_in_order": list(CUTS)}


def render(result: dict) -> str:
    lines = ["projection for the full run, from the pilot's ledger:",
             f"  {'step':34s} {'calls':>5s} {'pilot $':>9s} {'$/page':>9s} {'pages':>5s} {'full $':>9s}"]
    for step, row in result["steps"].items():
        lines.append(f"  {step:34s} {row['calls']:5d} {row['pilot_usd']:9.4f} {row['per_page_usd']:9.5f} "
                     f"{row['planned_pages']:5d} {row['projected_usd']:9.4f}")
    lines.append(f"  {'repeats (two extra runs)':34s} {'':5s} {'':9s} {'':9s} {'':5s} {result['repeats_usd']:9.4f}")
    lines.append(f"  total ${result['total_usd']:.2f} against a cap of ${result['cap_usd']:.0f}: "
                 + ("within the cap, the run may continue." if result["within_cap"] else
                    "OVER the cap. Stop and report. Cuts, in order: " + "; ".join(result["cuts_in_order"])))
    return "\n".join(lines)
