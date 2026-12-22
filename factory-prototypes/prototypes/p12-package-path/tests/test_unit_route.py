"""Who reaches the mirror through the broker (0138, 0144), over real HTTP on loopback."""

import json
import urllib.error
import urllib.request

import pytest

from adapters.environment.codes import LOCK_HASH_MISSING
from adapters.environment.node_npm.adapter import NodeNpm
from adapters.environment.python_pip.adapter import PythonPip
from factory import events as ev
from factory.broker import BrokerServer, Catalog
from factory.ledger import Ledger
from factory.netsvc import RunRegistry, start_in_thread
from p12 import testregistry as fixtures
from p12.gatecheck import CatalogueCheck
from p12.route import FLOW_NONE, FLOW_PACKAGE_MANAGER, FLOW_TYPED, Packages
from p12.testregistry import NPM, PYPI
from p15.envs import BuildFailed, Environments
from packages import MIDDLE, PLAIN, REGISTRY, YOUNG
from test_unit_mirror import setup  # noqa: F401 - the mirror fixture

pytestmark = pytest.mark.unit
TOKEN, RUN = "a" * 32, "run-1"
LOOPBACK = "127.0.0.0/8"
OTHER_NETWORK = "192.0.2.0/24"
REFUSED = (403, 404)


@pytest.fixture
def broker(setup, tmp_path):  # noqa: F811
    mirror, _ = setup()
    packages, registry = Packages(mirror), RunRegistry()
    registry.register(RUN, "cell-1", LOOPBACK)
    server = BrokerServer(("127.0.0.1", 0), ledger=Ledger(tmp_path / "ledger.jsonl"), registry=registry, catalog=Catalog(),
                          cell_tokens={}, packages=packages)
    start_in_thread(server)
    yield server, packages
    server.shutdown()
    server.server_close()


def ask(server, path, body=None):
    request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}{path}", data=json.dumps(body).encode() if body else None)
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return answer.status, answer.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


@pytest.mark.parametrize("flow,status", [(FLOW_NONE, 404), (FLOW_TYPED, 404), (FLOW_PACKAGE_MANAGER, 200)])
def test_an_agent_reaches_the_prefixes_under_f1_only(broker, flow, status):
    server, packages = broker
    packages.flow = flow
    assert ask(server, f"{ev.BROKER_PREFIX_NPM}{PLAIN}")[0] == status
    assert ask(server, f"{ev.BROKER_PREFIX_PYPI}simple/{PLAIN}/")[0] == status


def test_a_build_needs_its_token_and_gets_packages_only(broker):
    server, packages = broker
    path = f"{ev.BROKER_PREFIX_BUILD}{TOKEN}{ev.BROKER_PREFIX_NPM}{PLAIN}"
    assert ask(server, path)[0] in REFUSED
    packages.add_build(TOKEN, "build-1", "")
    assert ask(server, path)[0] == 200
    assert ask(server, path.replace(TOKEN, "b" * 32))[0] in REFUSED
    assert ask(server, f"{ev.BROKER_PREFIX_BUILD}{TOKEN}{ev.BROKER_PATH_REQUESTS}")[0] in REFUSED
    packages.remove_build(TOKEN)
    assert ask(server, path)[0] in REFUSED


def test_a_build_cells_network_opens_no_other_route(broker):
    server, packages = broker
    packages.flow = FLOW_PACKAGE_MANAGER
    packages.add_build(TOKEN, "build-1", LOOPBACK)
    assert ask(server, f"{ev.BROKER_PREFIX_BUILD}{TOKEN}{ev.BROKER_PREFIX_NPM}{PLAIN}")[0] == 200
    for path, body in ((f"{ev.BROKER_PREFIX_NPM}{PLAIN}", None), (ev.BROKER_PATH_REQUESTS, {"kind": "package"}), (ev.BROKER_PATH_CELL_EVENTS, {"kind": "x"})):
        status, answer = ask(server, path, body)
        assert status in REFUSED and json.loads(answer)["refusal"] == ev.REFUSAL_BAD_REQUEST


def test_a_build_peer_is_known_by_its_network():
    packages = Packages(None)
    packages.add_build(TOKEN, "build-1", OTHER_NETWORK)
    assert packages.is_build_peer("192.0.2.7") and packages.is_build_peer("::ffff:192.0.2.7")
    assert not packages.is_build_peer("127.0.0.1")


def test_nothing_is_built_without_an_edge(tmp_path):
    class Runtime:
        def image_digest(self, ref):
            return "sha256:0"
    with pytest.raises(BuildFailed, match=ev.CODE_NO_ROUTE_TO_A_MIRROR):
        Environments(Runtime(), "image", tmp_path).resolve("x", PythonPip(), "", "")


def lock_of(ecosystem, version):
    package = REGISTRY.find(ecosystem, PLAIN)
    data = fixtures.artifact(package, next(r for r in package.releases if r.version == version))[1]
    if ecosystem == PYPI:
        import hashlib
        return f"{PLAIN}=={version} --hash=sha256:{hashlib.sha256(data).hexdigest()}\n", ""
    entry = {"version": version, "resolved": f"https://registry.npmjs.org/{PLAIN}/-/{PLAIN}-{version}.tgz", "integrity": fixtures.integrity(data)}
    needs = {"dependencies": {PLAIN: "^1.0.0"}}
    return json.dumps({"lockfileVersion": 3, "packages": {"": needs, f"node_modules/{PLAIN}": entry}}), json.dumps(needs)


@pytest.mark.parametrize("ecosystem,builder", [(NPM, NodeNpm()), (PYPI, PythonPip())])
def test_the_gate_judges_a_lock_by_the_catalogue(setup, ecosystem, builder):  # noqa: F811
    mirror, _ = setup()
    check = CatalogueCheck.of(mirror)
    lock, manifest = lock_of(ecosystem, MIDDLE)
    assert builder.validate(lock, manifest, None) == []
    assert [c for c, _ in check.check(builder, lock)] == [ev.REFUSAL_NOT_IN_CATALOG]
    from test_unit_mirror import ASKER, metadata_path
    mirror.get(ecosystem, metadata_path(ecosystem, PLAIN), ASKER)
    assert check.check(builder, lock) == []
    young, _ = lock_of(ecosystem, YOUNG)
    assert [c for c, _ in check.check(builder, young)] == [ev.CODE_COOLDOWN_ACTIVE]


def test_a_lock_without_a_hash_never_reaches_the_catalogue():
    assert PythonPip().validate(f"{PLAIN}==1.0.0\n", "", None)[0][0] == LOCK_HASH_MISSING
