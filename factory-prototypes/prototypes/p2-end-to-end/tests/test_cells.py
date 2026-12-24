"""Free checks 5 and 6 through real cells: a scripted agent hands in the references for a whole plan, then fails on purpose
at each kind of gate; two cells at once keep their own policy, models and bill. No model is called: the provider is a fake."""

from __future__ import annotations

import dataclasses
import json
import os

import pytest

from factory import events as ev, fake_upstream as fake, task_types as types
from factory.gateway import GatewayPolicy, Upstream
from p2 import experiment as ex, gap, patches, recorder, repos, router as routing, runs, scripted, specs, workers as w
from p2.session import Session
from p20 import event_table as table, states as st

pytestmark = [pytest.mark.container]
KEY_VARIABLE, KEY_VALUE = "P2_TEST_PROVIDER_KEY", "not-a-real-key-but-compared-by-value"
PLAN_LIMIT_S = 1500
CALLS = 2
SPECS_ENV = "P2_SPECS"  # a part of the eight specs, comma-separated: for the slower runtime and for parallel parts


@pytest.fixture(scope="module")
def session(runtime):
    patch = pytest.MonkeyPatch()
    patch.setenv(KEY_VARIABLE, KEY_VALUE)
    upstream = fake.FakeUpstream().start()
    found = Session.open(runtime, "p2-cells", Upstream(upstream.base_url, api_key_env=KEY_VARIABLE), 5.0)
    yield found
    found.close()
    upstream.shutdown()
    patch.undo()


def crew(session, jobs, router, agent, name, tmp_path, **more):
    return w.AgentWorkers(session, runs.RealClock(), jobs, router, f"{session.plane.session}-{name}", agent, secret_values=(KEY_VALUE,),
                          recordings=tmp_path / "recordings", **more)


def hands_in(tier, job, _n):
    return scripted.ScriptedAgent([scripted.call_step(routing.MODELS[tier], CALLS), scripted.patch_step(job.task.reference())])


def test_part_b_goes_from_submission_to_the_last_merge_of_every_spec(session, tmp_path):
    """All eight specs as the paid run drives them, with the references as the agents' work."""
    names = tuple(filter(None, os.environ.get(SPECS_ENV, "").split(","))) or specs.ORDER
    work = ex.Experiment(session, "test-plan", hands_in, (KEY_VALUE,), tmp_path / "runs", tmp_path / "recordings")
    assert work.part_b(names)
    rows = ex.rows("test-plan", work.root)
    plan = {t.id: t for name in names for t in specs.plan(specs.load(name))}
    assert {r["task"]: r["outcome"] for r in rows} == dict.fromkeys(plan, w.MERGED), [(r["try"], r["findings"]) for r in rows if r["findings"]]
    merged_at, started = {r["task"]: r["gate_ended"] for r in rows}, {r["task"]: r["started"] for r in rows}
    assert all(merged_at[need] <= started[task.id] for task in plan.values() for need in task.needs if need in plan)
    assert all(len(r["calls"]) == CALLS and r["spent_usd"] > 0 and r["tier"] == routing.T2 for r in rows)
    assert all(not r["held_out"]["failed"] for r in rows if r["type"] in w.WITH_HELD_OUT)
    index = ex.index_of("test-plan", work.root)
    assert len(index) == len(plan) and all(i["whole"] and i["calls"] == CALLS and i["credentials_removed"] == 0 for i in index)
    assert not any(KEY_VALUE.encode() in p.read_bytes() for p in work.recordings.rglob("*.json"))
    # A run that stopped goes on where it was: every merge is made again from its patch, and no cell starts.
    if len(names) < len(specs.ORDER):
        assert work.part_b(names) and len(ex.rows("test-plan", work.root)) == len(rows)


def changed(task, edits):
    """The reference with something wrong in it."""
    base = specs.prepared(task)
    new = repos.patched(base, [task.reference()])
    return patches.between(base, edits(dict(new)))


def _outside(files):
    return files | {"README.md": files["README.md"] + b"\nMore.\n"}


def _badly_typed(files):
    return files | {"src/front.ts": files["src/front.ts"] + b"\nexport const wrong: number = \"text\";\n"}


def _breaks_a_test(files):
    return files | {"src/front.ts": files["src/front.ts"].replace(b"String(data.title)", b"String(data.title).toUpperCase()", 1)}


def _untested(files):
    lines = b"".join(b"  if (n === %d) {\n    return %d;\n  }\n" % (n, n * 7) for n in range(12))
    return files | {"src/front.ts": files["src/front.ts"] + b"\nexport function unused(n: number): number {\n" + lines + b"  return n;\n}\n"}


FAILURES = {"G0": _outside, "G1": _badly_typed, "G2": _breaks_a_test, "G3": _untested}


def test_each_kind_of_gate_refuses_then_the_task_moves_up_a_tier_and_the_same_failure_twice_parks(session, tmp_path):
    build = next(t for t in specs.plan(specs.load("title-tidy")) if t.type == types.FEATURE)
    made = runs.prepare(session.bench, (build.spec,))
    jobs, tasks = {}, []
    for gate in FAILURES:
        ident = f"fails-at-{gate.lower()}"
        jobs[ident] = w.Job(build, made.envs[build.spec], made.bases[build.id])
        tasks.append(runs.scheduled(ident, build, repository=ident))
    broken = {gate: changed(build, edit) for gate, edit in FAILURES.items()}

    def fails(_tier, job, n):
        gate = next(g for g, i in zip(FAILURES, jobs, strict=True) if jobs[i] is job)
        # The second try starts with the refused change in its files and adds nothing, so it fails in the same way.
        steps = [scripted.patch_step(broken[gate])] if n == 1 else [scripted.call_step(routing.SMALL_MODEL)]
        return scripted.ScriptedAgent(steps)
    crew_ = crew(session, {i: dataclasses.replace(j) for i, j in jobs.items()}, routing.Escalation(), fails, "failures", tmp_path)
    jobs = crew_.jobs
    scheduler = runs.drive(session, crew_, tasks, limit_s=PLAN_LIMIT_S)
    for gate, ident in zip(FAILURES, jobs, strict=True):
        rows = [r for r in crew_.rows if r["ledger_run"].split("-scripted-")[1].startswith(ident)]
        assert [(r["outcome"], r["tier"]) for r in rows] == [(w.REJECTED, routing.T2), (w.REJECTED, routing.T3)], (gate, rows)
        assert {f["gate"] for r in rows for f in r["findings"]} == {gate}
        assert scheduler.book.state(st.TASK, ident) == st.PARKED and scheduler.book.reasons[ident] == table.PARKED_REJECTED_TWICE


def test_single_tries_then_the_pairs_of_a_rejected_one_and_nothing_is_paid_for_twice(session, tmp_path):
    """Part A and the retry comparison as the paid run drives them: the retry starts with the refused change in its files."""
    build = next(t for t in specs.plan(specs.load("title-tidy")) if t.type == types.FEATURE)
    made = runs.prepare(session.bench, (build.spec,))
    refused = changed(build, _badly_typed)
    mended = patches.between(repos.patched(specs.prepared(build), [refused]), repos.patched(specs.prepared(build), [build.reference()]))

    def agent(tier, job, _n):
        if job.patch:
            return scripted.ScriptedAgent([scripted.patch_step(mended)] if tier == routing.T3 else [scripted.call_step(routing.MODELS[tier])])
        return scripted.ScriptedAgent([scripted.call_step(routing.MODELS[tier]), scripted.patch_step(refused if tier == routing.T2 else build.reference())])
    work = ex.Experiment(session, "test-singles", agent, (KEY_VALUE,), tmp_path / "runs", tmp_path / "recordings")
    wanted = [(build, tier, 1) for tier in (routing.T2, routing.T3)]
    for _ in range(2):
        assert work.part_a(made, wanted) and work.pairs(made)
        rows = {(r["part"], r["tier"]): r["outcome"] for r in ex.rows("test-singles", work.root)}
        assert rows == {(ex.PART_A, routing.T2): w.REJECTED, (ex.PART_A, routing.T3): w.ACCEPTED, (ex.PART_PAIRS, routing.T2): w.REJECTED, (ex.PART_PAIRS, routing.T3): w.ACCEPTED}
        assert len(ex.rows("test-singles", work.root)) == 4


def test_two_cells_at_once_have_their_own_policy_models_and_bill(session, tmp_path):
    """One is refused at its own budget and cut, one leaves a gap form, two others show that terms do not mix."""
    build = next(t for t in specs.plan(specs.load("title-tidy")) if t.type == types.TEST_WRITER)
    env, base = session.bench.remote("two-cells", specs.prepared(build))
    removed = {routing.T2: "OnlyInOne", routing.T3: "OnlyInTwo"}
    times = {routing.T2: 6, routing.T3: 3}
    tiers = {"cell-one": routing.T2, "cell-two": routing.T3, "cell-poor": routing.T2, "cell-asks": routing.T3}

    def agent(tier, job, _n):
        ident = next(i for i, j in jobs.items() if j is job)
        other = routing.MODELS[routing.T3 if tier == routing.T2 else routing.T2]
        if ident == "cell-poor":
            return scripted.ScriptedAgent([scripted.call_step(routing.MODELS[tier], 2, pad=2_000_000), {"sleep": 60}])
        if ident == "cell-asks":
            form = '{"clause": "C1", "question": "Which one?", "options": ["this", "that"]}'
            return scripted.ScriptedAgent([{"write": {gap.FILE: form}}])
        return scripted.ScriptedAgent([scripted.call_step(routing.MODELS[tier], times[tier], tools=["Bash", *removed.values()]), {"sleep": 6},
                                       scripted.call_step(other), scripted.patch_step(build.reference())],
                                      GatewayPolicy(removed_tool_names=frozenset({removed[tier]})))
    jobs = {ident: w.Job(build, env, base, run=n) for n, ident in enumerate(tiers)}
    crew_ = crew(session, jobs, routing.OneTry(tiers), agent, "terms", tmp_path)
    scheduler = runs.drive(session, crew_, [runs.scheduled(i, build, repository=i) for i in jobs], limit_s=PLAN_LIMIT_S)
    by = {next(i for i, j in jobs.items() if r["repeat"] == j.run): r for r in crew_.rows}
    for ident in ("cell-one", "cell-two"):
        row, tier = by[ident], tiers[ident]
        assert row["outcome"] == w.ACCEPTED, row["findings"]
        events = session.plane.ledger.events(run=row["ledger_run"])
        gone = {e["data"].get("name") for e in events if e["kind"] == ev.KIND_TOOL_DEFINITION_REMOVED}
        assert gone == {removed[tier]}
        assert len(row["calls"]) == times[tier] and row["spent_usd"] == pytest.approx(sum(c["usd"] for c in row["calls"]))
        assert [e["kind"] for e in events].count(ev.KIND_MODEL_NOT_ALLOWED) == 1
    if runs.slots_of(session.bench.runtime) > 1:
        one, two = by["cell-one"], by["cell-two"]
        assert one["calls"][0]["started"] < two["calls"][-1]["ended"] + 6 and two["started"] < one["started"] + one["cell_s"]
    assert (by["cell-poor"]["outcome"], by["cell-poor"]["reason"]) == (w.CUT, routing.OUT_OF_BUDGET)
    assert by["cell-poor"]["spent_usd"] <= routing.BUDGET_USD[routing.T2] and by["cell-poor"]["refused_scopes"][0] == by["cell-poor"]["cell_scope"]
    assert by["cell-asks"]["outcome"] == w.GAP and scheduler.book.reasons["cell-asks"] == table.PARKED_SPEC_GAP
    assert crew_.gaps[0]["clause"] == "C1"
    assert by["cell-one"]["blocked"] == by["cell-two"]["blocked"] == 0
    assert all(recorder.REMOVED not in p.read_text() for p in (tmp_path / "recordings").rglob("*.json"))


def test_the_real_agent_sends_the_model_and_the_effort_it_was_told(session, tmp_path):
    """Claude Code at its pinned version against the provider that is a fake: what the pilot confirms with money, without any."""
    task = next(t for t in specs.plan(specs.load("title-tidy")) if t.type == types.TEST_WRITER)
    env, base = session.bench.remote("real-agent", specs.prepared(task))
    tiers = {f"agent-{tier.lower()}": tier for tier in routing.MODELS}
    crew_ = crew(session, {i: w.Job(task, env, base) for i in tiers}, routing.OneTry(tiers), w.real_agent, "real-agent", tmp_path)
    runs.drive(session, crew_, [runs.scheduled(i, task, repository=i) for i in tiers], limit_s=PLAN_LIMIT_S)
    assert {r["tier"] for r in crew_.rows} == set(routing.MODELS)
    for row in crew_.rows:
        # The ledger names the model that answered, which here is the fake; what was asked for is in the recording.
        asked = [json.loads(p.read_text())["request"] for p in sorted((crew_.recordings / row["try"]).glob("[0-9]*.json"))]
        assert len(asked) == len(row["calls"]) and {routing.MODELS[row["tier"]]} == {a["model"] for a in asked} - {routing.SMALL_MODEL}
        mine = [a for a in asked if a["model"] != routing.SMALL_MODEL]
        assert {(a["output_config"]["effort"], a["max_tokens"]) for a in mine} == {(routing.EFFORT, routing.MAX_OUTPUT_TOKENS)}
        assert {c["effort"] for c in row["calls"]} >= {routing.EFFORT}
        assert row["not_recorded"] == row["blocked"] == 0
    assert all(i["whole"] and i["credentials_removed"] == 0 for i in crew_.index)
