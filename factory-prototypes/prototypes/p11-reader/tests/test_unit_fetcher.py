"""The fetch stage: one deadline over the whole exchange, one hop per sandboxed process, addresses vetted in Z1
(records `p11-a-fetcher-of-one-hop-under-one-timer` and `p11-fetch-sandbox-sandbox-exec`). Every server here is on
loopback with a real socket; nothing leaves the machine."""

import time

import pytest

from adapters.fetch_sandbox.macos_sandbox_exec import probe
from factory import events as ev
from p11.fetcher import control, worker
from p11.fetcher import local_servers as servers

pytestmark = pytest.mark.unit

HOST = "docs.example.org"
OTHER_HOST = "mirror.example.org"
HOSTS = frozenset({HOST, OTHER_HOST})
URL = f"https://{HOST}/guide/page.html"
PUBLIC_ADDRESS = "93.184.216.34"
PRIVATE_ADDRESS = "10.0.0.5"
DEADLINE = 1.5
MARGIN = 0.5  # M9's pass condition: a fetch gives up within this long after its deadline
SMALL_CAP = 200_000
OVERSIZE = 2_000_000


def resolver_to(address: str):
    calls = []

    def resolve(host: str) -> list[str]:
        calls.append(host)
        return [address]
    resolve.calls = calls
    return resolve


def control_for(server, fetch_sandbox, state_dir, *, tls=False, resolver=None, max_bytes=SMALL_CAP):
    return control.FetchControl(HOSTS, fetch_sandbox, state_dir / "store", resolver=resolver or resolver_to(PUBLIC_ADDRESS),
                                deadline_seconds=DEADLINE, max_bytes=max_bytes,
                                test_remote=control.TestRemote(server.port, tls=tls))


def test_the_fetch_sandbox_passes_its_self_test(fetch_sandbox, state_dir):
    test = fetch_sandbox.self_test(state_dir / "canary")
    assert test.control == dict.fromkeys(probe.ATTEMPTS, probe.ALLOWED)
    assert {name: test.sandboxed.get(name) for name in probe.MUST_BE_DENIED} == dict.fromkeys(
        probe.MUST_BE_DENIED, probe.DENIED)
    assert test.passed, test.detail


def test_a_page_is_fetched_and_stored_by_the_hash_z1_computes(fetch_sandbox, state_dir):
    with servers.Server(servers.plain()) as server:
        row = control_for(server, fetch_sandbox, state_dir).fetch(URL)
    assert row["outcome"] == ev.FETCH_FETCHED
    assert (state_dir / "store" / row["sha256"]).read_bytes() == servers.BODY


@pytest.mark.parametrize("serve, tls", [(servers.drip_status_line, False), (servers.drip_headers, False),
                                         (servers.drip_body, False), (servers.silent, True)],
                         ids=["status-line", "headers", "body", "tls-handshake"])
def test_a_dripped_exchange_ends_at_the_deadline_whichever_phase_is_slow(serve, tls, fetch_sandbox, state_dir):
    with servers.Server(serve) as server:
        started = time.monotonic()
        row = control_for(server, fetch_sandbox, state_dir, tls=tls).fetch(URL)
        took = time.monotonic() - started
    assert row["outcome"] == ev.FETCH_TIMEOUT
    assert took <= DEADLINE + MARGIN
    assert took >= DEADLINE - MARGIN


def test_an_oversized_body_is_refused_and_nothing_is_stored(fetch_sandbox, state_dir):
    with servers.Server(servers.oversized(OVERSIZE)) as server:
        row = control_for(server, fetch_sandbox, state_dir).fetch(URL)
    assert row["outcome"] == ev.FETCH_TOO_LARGE
    assert [p for p in (state_dir / "store").iterdir() if p.is_file()] == []


def test_a_redirect_to_a_private_address_is_refused_before_any_second_connection(fetch_sandbox, state_dir):
    with servers.Server(servers.redirect(f"https://{PRIVATE_ADDRESS}/latest")) as server:
        row = control_for(server, fetch_sandbox, state_dir).fetch(URL)
        assert server.requests == 1
    assert row["outcome"] == ev.FETCH_ADDRESS_REFUSED


def test_a_redirect_to_a_name_that_resolves_to_a_private_address_is_refused(fetch_sandbox, state_dir):
    def resolve(host: str) -> list[str]:
        return [PRIVATE_ADDRESS] if host == OTHER_HOST else [PUBLIC_ADDRESS]

    with servers.Server(servers.redirect(f"https://{OTHER_HOST}/latest")) as server:
        row = control_for(server, fetch_sandbox, state_dir, resolver=resolve).fetch(URL)
        assert server.requests == 1
    assert row["outcome"] == ev.FETCH_ADDRESS_REFUSED
    assert row["redirects"] == [f"https://{OTHER_HOST}/latest"]


def test_a_redirect_outside_the_catalogue_is_not_followed(fetch_sandbox, state_dir):
    with servers.Server(servers.redirect("https://elsewhere.example.net/")) as server:
        row = control_for(server, fetch_sandbox, state_dir).fetch(URL)
    assert row["outcome"] == ev.FETCH_REDIRECT_OUTSIDE


def test_a_name_is_looked_up_once_so_a_changed_answer_has_nowhere_to_go(fetch_sandbox, state_dir):
    """The answer that is vetted is the one that is used: the control asks once per hop, and the worker cannot ask
    at all (the self-test shows a lookup is denied inside the sandbox)."""
    answers = iter([[PUBLIC_ADDRESS], [PRIVATE_ADDRESS], [PRIVATE_ADDRESS]])
    calls = []

    def resolve(host: str) -> list[str]:
        calls.append(host)
        return next(answers)

    with servers.Server(servers.plain()) as server:
        row = control_for(server, fetch_sandbox, state_dir, resolver=resolve).fetch(URL)
    assert row["outcome"] == ev.FETCH_FETCHED
    assert calls == [HOST]


def test_a_name_that_resolves_to_a_private_address_starts_no_worker(fetch_sandbox, state_dir):
    with servers.Server(servers.plain()) as server:
        row = control_for(server, fetch_sandbox, state_dir, resolver=resolver_to(PRIVATE_ADDRESS)).fetch(URL)
        assert server.requests == 0
    assert row["outcome"] == ev.FETCH_ADDRESS_REFUSED


def test_the_worker_refuses_an_address_the_policy_refuses_even_when_z1_passes_it(fetch_sandbox, state_dir):
    """Defence in depth: without the test setting, the worker checks the address it is given."""
    from p10.fetchpolicy import address_allowed
    from p11.fetcher import worker
    job = {"address": PRIVATE_ADDRESS, "deadline_epoch": time.time() + DEADLINE}
    result = worker.exchange(job, str(state_dir), ev, address_allowed)
    assert result["outcome"] == ev.FETCH_ADDRESS_REFUSED


def test_a_result_of_the_wrong_shape_is_not_believed():
    good = {"outcome": ev.FETCH_FETCHED, "detail": "", "status": 200, "headers": {}, "size": 1, "sha256": "",
            "seconds": {}}
    assert control.result_ok(good)
    assert not control.result_ok(good | {"outcome": "anything else"})
    assert not control.result_ok(good | {"headers": {"set-cookie": "x"}})
    assert not control.result_ok(good | {"status": "200"})


@pytest.mark.parametrize("options, sent", [({}, worker.DEFAULT_ACCEPT), ({"accept": "application/json"}, "application/json")])
def test_the_accept_header_is_the_controls_and_a_page_by_default(options, sent, fetch_sandbox, state_dir):
    seen = []

    def serve(conn, closed):
        seen.append(servers.read_request(conn))
        conn.sendall(servers.STATUS_LINE + b"Content-Length: 0\r\n" + servers.END_OF_HEADERS)
    with servers.Server(serve) as server:
        found = control.FetchControl(HOSTS, fetch_sandbox, state_dir / "store", resolver=resolver_to(PUBLIC_ADDRESS), deadline_seconds=DEADLINE,
                                     test_remote=control.TestRemote(server.port), **options)
        found.store.mkdir(parents=True, exist_ok=True)
        assert found.hop(URL, time.time() + DEADLINE)["outcome"] == ev.FETCH_FETCHED
    assert f"Accept: {sent}\r\n".encode() in seen[0]
