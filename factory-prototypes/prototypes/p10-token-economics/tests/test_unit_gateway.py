"""The client and the gateway session: metering, the caps, the ceilings, and no key in the harness."""

import threading

import pytest

from factory import events as ev
from factory.gateway import PriceTable
from factory.ledger import Ledger
from fakes import REFUSE_MARK, TRUNCATE_MARK, USAGE, FakeProvider
from p10 import answers, budget, client, counting, gateway_session, state
from p10.counting import Count, TokenCounter

pytestmark = pytest.mark.unit

SCHEMA = answers.schema(answers.statuses_for(answers.LEVEL_INERT))
SYSTEM = "system prompt"
CONTENT = "some page content"
STEP = "answer:R1"
UNIT = "page#q1|R1|0"
UNKNOWN_MODEL = "claude-unknown-9"
NOT_A_KEY = "sk-test-not-a-real-key"
PROVIDER_URL = gateway_session.UPSTREAM
STALE_PID = "999999"


@pytest.fixture
def session(tmp_path, monkeypatch):
    """A real gateway on loopback in front of a fake provider, started the way the operator's script starts it."""
    provider = FakeProvider()
    monkeypatch.setattr(gateway_session, "UPSTREAM", provider.base_url)
    ledger_file = tmp_path / "ledgers" / "gateway.jsonl"

    class Session:
        def start(self, cap):
            self.server, self.spent_at_start = gateway_session.build(cap, 0, ledger_file)
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
            self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
            self.spend = budget.LedgerSpend(ledger_file)
            self.harness = Ledger(tmp_path / "ledgers" / f"harness-{cap}.jsonl")
            self.client = client.GatewayClient(self.harness, budget.SoftStop(self.spend, cap), self.url)
            return self

        def stop(self):
            self.server.shutdown()
            self.server.server_close()

    current = Session()
    current.provider, current.ledger_file = provider, ledger_file
    yield current
    if hasattr(current, "server"):
        current.stop()
    provider.shutdown()


def ask(session, model=client.MODEL_SONNET, content=CONTENT, max_tokens=1000, input_tokens=100):
    return session.client.call(step=STEP, unit=UNIT, model=model, system=SYSTEM,
                               content=[client.cached_block(content), client.text_block("QUESTION: q")],
                               schema=SCHEMA, effort=answers.EFFORT, max_tokens=max_tokens, input_tokens=input_tokens)


def test_a_call_is_metered_by_the_gateway_and_carries_no_key_tools_or_sampling(session):
    session.start(35.0)
    reply = ask(session)
    assert reply.ok and reply.data == session.provider.reply
    expected = PriceTable().cost(client.MODEL_SONNET, USAGE)
    assert reply.cost_usd == pytest.approx(expected) and session.spend.total() == pytest.approx(expected)
    sent = session.provider.bodies[-1]
    assert "tools" not in sent and "temperature" not in sent and "fallbacks" not in sent
    assert sent["output_config"] == {"effort": answers.EFFORT, "format": {"type": "json_schema", "schema": SCHEMA}}
    assert sent["thinking"] == {"type": "adaptive"} and sent["messages"][0]["content"][0]["cache_control"]
    seen = session.provider.headers_seen[-1]
    assert seen["anthropic-version"] == client.API_VERSION and "anthropic-beta" not in seen
    events = session.harness.events(kind=ev.KIND_P10_CALL)
    assert events[-1]["data"]["step"] == STEP and events[-1]["data"]["unit"] == UNIT
    assert CONTENT not in str(events[-1]["data"]), "the harness ledger keeps no text"
    gateway_calls = Ledger(session.ledger_file).events(kind=ev.KIND_MODEL_CALL)
    assert gateway_calls[-1]["run"] == budget.RUN and gateway_calls[-1]["data"]["tools_forwarded"] == []


def test_the_budget_survives_a_restart_and_the_gateway_refuses_past_the_cap(session):
    one_call = PriceTable().cost(client.MODEL_SONNET, USAGE)
    session.start(35.0)
    ask(session), ask(session)
    session.stop()
    restarted = session.start(one_call * 2.5)  # a cap below what a third call would reach
    assert restarted.spent_at_start == pytest.approx(one_call * 2)
    restarted.client.soft_stop = None  # take the client's own stop away to see the gateway's
    assert ask(restarted).ok
    with pytest.raises(client.BudgetStop):
        ask(restarted)
    assert Ledger(session.ledger_file).events(kind=ev.KIND_BUDGET_EXCEEDED)


def test_the_soft_stop_comes_before_the_gateways_refusal(session):
    one_call = PriceTable().cost(client.MODEL_SONNET, USAGE)
    session.start(one_call * 10)
    session.client.soft_stop = budget.SoftStop(session.spend, one_call * 10, margin_usd=one_call * 8.5)
    assert ask(session).ok and ask(session).ok
    with pytest.raises(client.BudgetStop):
        ask(session)
    assert len(session.provider.bodies) == 2
    refused = session.harness.events(kind=ev.KIND_P10_CALL_REFUSED)
    assert refused[-1]["data"]["reason"] == client.OUTCOME_SOFT_STOP


def test_calls_over_the_ceilings_are_never_sent(session):
    session.start(35.0)
    over_cost = ask(session, input_tokens=190_000, max_tokens=8000)
    assert over_cost.outcome == client.OUTCOME_OVER_CEILING
    haiku_big = ask(session, model=client.MODEL_HAIKU, input_tokens=client.HAIKU_INPUT_CEILING)
    assert haiku_big.outcome == client.OUTCOME_TOO_LARGE
    unknown = ask(session, model=UNKNOWN_MODEL)
    assert unknown.outcome == client.OUTCOME_OVER_CEILING
    assert session.provider.bodies == []
    assert ask(session, model=client.MODEL_HAIKU, input_tokens=90_000).ok
    assert client.worst_case_usd(PriceTable(), client.MODEL_SONNET, 150_000 + client.PROMPT_OVERHEAD_TOKENS, 8000) \
        <= budget.PER_CALL_CEILING_USD, "a raw page at the 150,000-token limit must fit under the per-call ceiling"


def test_refusals_and_truncations_are_outcomes_and_still_metered(session):
    session.start(35.0)
    refused = ask(session, content=REFUSE_MARK)
    truncated = ask(session, content=TRUNCATE_MARK)
    assert refused.outcome == client.OUTCOME_REFUSED and truncated.outcome == client.OUTCOME_TRUNCATED
    assert refused.data == {} and not refused.ok and refused.cost_usd > 0
    assert answers.parse(refused, answers.LEVEL_INERT) == (answers.STATUS_FAILED, "")
    assert session.spend.calls() == 2
    assert all(body.get("fallbacks") is None for body in session.provider.bodies)


def test_an_invalid_reply_is_not_an_answer(session):
    session.provider.reply = {"status": "maybe", "answer": 3}
    session.start(35.0)
    reply = ask(session)
    assert reply.ok and answers.parse(reply, answers.LEVEL_INERT) == (answers.STATUS_FAILED, "")


def test_token_counts_are_cached_and_never_estimated(session, tmp_path):
    session.start(35.0)
    cache = tmp_path / "tokens.jsonl"
    counter = TokenCounter(session.client, cache, session.harness)
    text = "word " * 400
    first = counter.count(text)
    assert first == Count(len(text) // 4 + 1, True) and counter.requests == 2  # the content and the baseline
    assert counter.count(text) == first and counter.requests == 2
    offline = TokenCounter(None, cache)
    assert offline.count(text) == first
    assert offline.count("never counted before") == Count(reason=counting.UNAVAILABLE)
    assert counter.count("x" * (counting.MAX_BYTES + 1)) == Count(reason=counting.TOO_LARGE)
    assert counter.count("") == Count(0, True)
    assert session.spend.total() == 0.0, "counting is not a model call"
    assert len(session.harness.events(kind=ev.KIND_TOKEN_COUNT)) == 2


def test_the_session_refuses_caps_above_35_and_the_client_refuses_non_loopback(tmp_path):
    with pytest.raises(ValueError):
        gateway_session.build(budget.HARD_CAP_USD + 1, 0, tmp_path / "g.jsonl")
    with pytest.raises(ValueError):
        budget.SoftStop(budget.LedgerSpend(tmp_path / "g.jsonl"), budget.HARD_CAP_USD + 0.01)
    with pytest.raises(ValueError):
        client.GatewayClient(Ledger(tmp_path / "h.jsonl"), None, PROVIDER_URL)
    assert gateway_session.main(["--cap", "36", "--dry-run"]) == 2
    assert gateway_session.main(["--cap", "3", "--dry-run"]) == 0


def test_one_gateway_per_ledger(tmp_path):
    lock = tmp_path / "gateway.lock"
    assert gateway_session.take_lock(lock) is True
    assert gateway_session.take_lock(lock) is False  # this process holds it
    lock.write_text(STALE_PID)
    assert gateway_session.take_lock(lock) is True  # a stale lock from a process that is gone


@pytest.mark.parametrize("name", state.KEY_ENVS)
def test_harness_entry_points_refuse_to_hold_a_provider_key(monkeypatch, name):
    monkeypatch.setenv(name, NOT_A_KEY)
    with pytest.raises(SystemExit) as stopped:
        state.refuse_provider_key()
    assert name in str(stopped.value)


def test_text_for_the_terminal_loses_control_characters():
    assert state.printable("ok\x1b[2J\x07\u202e!\n") == "ok[2J!\n"
