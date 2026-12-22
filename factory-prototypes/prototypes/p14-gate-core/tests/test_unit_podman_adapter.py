"""0042: Podman refuses --dns and --dns-search together with --network none, so a gate cell must not be given them."""

import pytest

from adapters.sandbox.interface import NETWORK_NONE, CellSpec
from adapters.sandbox.podman.adapter import PodmanRuntime

pytestmark = pytest.mark.unit
NAME = "cell"
IMAGE = "image"
RESOLVER = "10.0.0.2"
RUN_NETWORK = "factory-run-net"
DNS = "--dns"
DNS_SEARCH = "--dns-search"
NETWORK = "--network"
NO_SEARCH_DOMAIN = "."
NO_RESOLVER = "none"


class Capture(PodmanRuntime):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[str, ...]] = []

    def _cli(self, *args, **kwargs):
        self.calls.append(args)


def start(network: str, dns: str | None = None) -> tuple[str, ...]:
    runtime = Capture()
    runtime.start_cell(CellSpec(name=NAME, image=IMAGE, network=network, command=[], dns=dns))
    return runtime.calls[0]


def test_a_cell_with_no_network_gets_neither_dns_flag():
    argv = start(NETWORK_NONE)
    assert argv[argv.index(NETWORK) + 1] == NETWORK_NONE
    assert DNS not in argv and DNS_SEARCH not in argv


def test_a_cell_on_a_run_network_keeps_its_resolver_and_empty_search_domain():
    argv = start(RUN_NETWORK, dns=RESOLVER)
    assert argv[argv.index(DNS) + 1] == RESOLVER
    assert argv[argv.index(DNS_SEARCH) + 1] == NO_SEARCH_DOMAIN


def test_a_cell_on_a_run_network_with_no_resolver_gets_dns_none():
    """A build cell (0144). Podman 6.2.1 refuses to start a cell with `--dns none` and a search domain."""
    argv = start(RUN_NETWORK)
    assert argv[argv.index(DNS) + 1] == NO_RESOLVER
    assert DNS_SEARCH not in argv
