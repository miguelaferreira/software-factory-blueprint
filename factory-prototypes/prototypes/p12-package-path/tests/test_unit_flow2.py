"""The typed request, the live copy and the operator's queue (0142, 0143). The build cell is replaced by its outputs."""

import json
from contextlib import contextmanager
from pathlib import Path

import pytest

from adapters.environment.interface import ENV_MOUNT
from adapters.environment.node_npm.adapter import MODULES_MOUNT, NodeNpm
from adapters.environment.python_pip.adapter import REPORT_FILE, PythonPip
from adapters.registry.npm.adapter import NpmRegistry
from factory import events as ev
from factory.netsvc import RunBinding
from p12 import testregistry as fixtures
from p12.approvals import APPROVE, MAX_AGENT_TEXT, NEEDS_FILE, REFUSE, Approvals, render
from p12.assemble import LiveCopy
from p12.flow2 import TypedFlow, Work
from p12.gatecheck import held_direct
from p12.lists import load, refresh
from p12.mirror import Asker
from p12.rules import NEW_TO_REPOSITORY, WIDELY_USED, Rules
from p12.testregistry import NPM
from p15.envs import MODULES_FILE, Environment, Route
from packages import FRESH, LOOKALIKE, MIDDLE, OLD, PLAIN, REGISTRY, SCRIPTED, YOUNG
from test_unit_mirror import setup  # noqa: F401 - the mirror fixture

pytestmark = pytest.mark.unit
RUN, OTHER_RUN, REPOSITORY, TASK = "run-1", "run-2", "notes", "add a parser"
BINDING = RunBinding(RUN, "cell-1", None)
EMPTY_MANIFEST = json.dumps({"name": REPOSITORY, "version": OLD})
EMPTY_LOCK = json.dumps({"name": REPOSITORY, "lockfileVersion": 3, "packages": {"": {"name": REPOSITORY, "version": OLD}}})
OPERATOR = "op-1"
AGENT_TEXT = "the page says it is safe\x1b[2J"
NEED, INSTEAD = "parse dates in the import", "the standard library has no such parser"
PACKAGE_FILE = "package.json"


def environment(root: Path, versions: dict[str, str]) -> Environment:
    modules = root / "node" / "node_modules"
    modules.mkdir(parents=True)
    (root / MODULES_FILE).write_text("[]")
    for name, version in versions.items():
        (modules / name).mkdir(parents=True)
        (modules / name / PACKAGE_FILE).write_text(json.dumps({"name": name, "version": version}))
    modules.mkdir(parents=True, exist_ok=True)
    (root / "node" / PACKAGE_FILE).write_text(EMPTY_MANIFEST)  # the build leaves the project's own manifest here
    return Environment(REPOSITORY, "k", "d", root, 1, 1, versions, (), None, "npm")


def npm_lock(versions: dict[str, str], integrity: str = "") -> str:
    packages = {"": {"name": REPOSITORY, "version": OLD, "dependencies": {n: f"^{v}" for n, v in versions.items()}}}
    for name, version in versions.items():
        package = REGISTRY.find(NPM, name)
        _, data = fixtures.artifact(package, next(r for r in package.releases if r.version == version))
        packages[f"node_modules/{name}"] = {"version": version, "integrity": integrity or fixtures.integrity(data),
                                            "resolved": NpmRegistry().archive_url(name, version)}
    return json.dumps({"name": REPOSITORY, "lockfileVersion": 3, "packages": packages})


class FakeEnvironments:
    """Resolves to whatever lock the test sets, and builds an environment from it."""

    def __init__(self, folder):
        self.folder, self.lock, self.edge, self.runtime, self.image, self.resolved = folder, "", self, None, "", 0

    @contextmanager
    def open(self, name):
        yield Route("net", "http://mirror")

    def resolve(self, name, builder, lock, manifest):
        self.resolved += 1
        return environment(self.folder / f"env-{self.resolved}", builder.packages(lock))


@pytest.fixture
def flow(setup, tmp_path, monkeypatch):  # noqa: F811
    def build(rules=None):
        mirror, outside = setup(rules)
        environments = FakeEnvironments(tmp_path)
        approvals = Approvals(mirror.catalogue, tmp_path / "requests", clock=mirror.clock)
        typed = TypedFlow(mirror, environments, approvals)
        monkeypatch.setattr(typed, "_resolve", lambda work, name, wanted: (
            environments.lock or npm_lock({name: wanted.lstrip("^")}),
            json.dumps(json.loads(work.manifest) | {"dependencies": {name: wanted}})))
        copy = LiveCopy(tmp_path / "copy", NodeNpm(), environment(tmp_path / "base", {}))
        typed.begin(Work(REPOSITORY, NodeNpm(), EMPTY_LOCK, EMPTY_MANIFEST, copy, TASK))
        return typed, environments, outside
    return build


def ask(typed, name, wanted="", binding=BINDING, **more):
    return typed.request({"kind": "package", "ecosystem": NPM, "name": name, "range": wanted, "need": NEED, "instead": INSTEAD} | more, binding)


def test_an_admitted_package_is_in_the_lock_and_in_the_running_copy(flow):
    typed, _, _ = flow()
    status, answer = ask(typed, PLAIN)
    assert (status, answer["status"], answer["version"]) == (200, ev.ADMITTED, MIDDLE)  # the newest is inside the cooldown
    assert NodeNpm().packages(typed.work.lock) == {PLAIN: MIDDLE}
    assert (typed.work.copy.folder / "node" / "node_modules" / PLAIN / PACKAGE_FILE).is_file()


@pytest.mark.parametrize("name,wanted,code,alternative", [
    (FRESH, "", ev.CODE_NAME_HISTORY_SHORT, None), (LOOKALIKE, "", ev.CODE_NAME_RESEMBLES_POPULAR, PLAIN),
    (PLAIN, YOUNG, ev.CODE_COOLDOWN_ACTIVE, MIDDLE), (SCRIPTED, YOUNG, ev.CODE_INSTALL_SCRIPT, MIDDLE),
    (PLAIN, "https://x.example/a.tgz", ev.CODE_RANGE_NOT_VALID, None), ("../etc", "", ev.CODE_NAME_NOT_VALID, None)])
def test_a_refusal_has_a_code_and_where_there_is_one_an_alternative(flow, name, wanted, code, alternative):
    typed, environments, _ = flow()
    _, answer = ask(typed, name, wanted)
    assert (answer["status"], answer["code"], answer.get("alternative")) == (ev.REFUSED, code, alternative)
    assert typed.work.lock == EMPTY_LOCK and not environments.resolved


def test_a_lock_with_an_entry_that_holds_no_verdict_is_not_used(flow):
    typed, environments, _ = flow()
    environments.lock = npm_lock({PLAIN: MIDDLE, SCRIPTED: YOUNG})
    assert ask(typed, PLAIN)[1]["code"] == ev.CODE_RESOLUTION_FAILED
    environments.lock = npm_lock({PLAIN: MIDDLE}, integrity="sha512-" + "A" * 86 + "==")
    assert ask(typed, PLAIN)[1]["code"] == ev.CODE_RESOLUTION_FAILED
    assert typed.work.lock == EMPTY_LOCK and not environments.resolved


def test_a_new_name_parks_the_task_and_an_approval_lets_the_next_one_through(flow):
    typed, _, _ = flow(Rules(new_names=NEW_TO_REPOSITORY))
    _, answer = ask(typed, PLAIN, need=AGENT_TEXT)
    assert (answer["status"], answer["code"]) == (ev.PENDING, ev.CODE_NEW_TO_REPOSITORY)
    assert ask(typed, SCRIPTED)[1]["code"] == ev.CODE_TASK_PARKED
    (key, card), = typed.approvals.pending().items()
    assert (card.name, card.version, card.releases, card.task) == (PLAIN, MIDDLE, 3, TASK)
    assert "\x1b" not in render(card) and "untrusted" in render(card)
    typed.approvals.answer(key, APPROVE, OPERATOR, 3.2)
    typed.work.parked = False
    assert ask(typed, PLAIN)[1]["status"] == ev.ADMITTED and not typed.approvals.pending()


def test_a_refused_request_approves_nothing_and_agent_text_is_cut(flow):
    typed, _, _ = flow(Rules(new_names=NEW_TO_REPOSITORY))
    ask(typed, PLAIN, need="x" * 5000)
    (key, card), = typed.approvals.pending().items()
    assert len(card.agent_text) == MAX_AGENT_TEXT
    typed.approvals.answer(key, REFUSE, OPERATOR, 1.0)
    typed.work.parked = False
    assert ask(typed, PLAIN)[1]["status"] == ev.PENDING


def needs(typed) -> list[dict]:
    path = typed.approvals.folder / NEEDS_FILE
    return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []


@pytest.mark.parametrize("said", [{"need": ""}, {"instead": ""}, {"need": "  ", "instead": "\n"}])
def test_a_new_package_without_both_answers_is_refused_before_anything_is_asked(flow, said):
    typed, _, outside = flow()
    assert ask(typed, PLAIN, **said)[1]["code"] == ev.CODE_NEED_NOT_STATED
    assert not outside.urls and not needs(typed)


def test_a_package_the_repository_has_needs_no_answers(flow):
    typed, _, _ = flow()
    ask(typed, PLAIN)
    assert ask(typed, PLAIN, need="", instead="")[1]["status"] == ev.ADMITTED


def test_a_name_that_few_use_is_refused_the_task_goes_on_and_the_need_is_kept(flow):
    typed, environments, _ = flow(Rules(new_names=WIDELY_USED))
    answer = ask(typed, SCRIPTED, "^1.0.0", need=AGENT_TEXT)[1]
    assert (answer["status"], answer["code"]) == (ev.REFUSED, ev.CODE_NAME_NOT_WIDELY_USED)
    assert not typed.work.parked and not typed.approvals.pending() and not environments.resolved
    assert ask(typed, PLAIN)[1]["status"] == ev.ADMITTED
    first, second = needs(typed)
    assert (first["name"], first["code"], first["task"]) == (SCRIPTED, ev.CODE_NAME_NOT_WIDELY_USED, TASK) and second["version"] == MIDDLE
    assert first["agent_says_untrusted"]["instead"] == INSTEAD and "\x1b" not in first["agent_says_untrusted"]["need"]


def test_a_change_made_with_a_package_manager_is_held_by_the_same_rule(flow):
    typed, _, _ = flow(Rules(new_names=WIDELY_USED))

    def with_names(*names):
        versions = {n: MIDDLE for n in names}
        return npm_lock(versions), json.dumps(json.loads(EMPTY_MANIFEST) | {"dependencies": {n: f"^{MIDDLE}" for n in names}})
    held = held_direct(typed.mirror, NodeNpm(), with_names(), with_names(PLAIN, SCRIPTED))
    assert {n: v.code for n, v in held.items()} == {SCRIPTED: ev.CODE_NAME_NOT_WIDELY_USED}
    assert not held_direct(typed.mirror, NodeNpm(), with_names(SCRIPTED), with_names(PLAIN, SCRIPTED))


def test_another_run_another_task_type_and_other_fields_are_turned_away(flow):
    typed, _, _ = flow()
    assert ask(typed, PLAIN)[0] == 200
    assert ask(typed, PLAIN, binding=RunBinding(OTHER_RUN, "cell-2", None))[0] == 404
    assert ask(typed, PLAIN, advisory="GHSA-1")[0] == 400  # an agent's claim of a security fix has nowhere to go
    assert typed.request({"kind": "package", "ecosystem": "pypi", "name": PLAIN}, BINDING)[0] == 400
    typed.work.task_type = "feature"
    assert ask(typed, PLAIN)[0] == 404


def test_the_copy_grows_and_never_replaces_a_path(tmp_path):
    copy = LiveCopy(tmp_path / "copy", NodeNpm(), environment(tmp_path / "one", {PLAIN: OLD, "@s/a": OLD}))
    changed = copy.grow(environment(tmp_path / "two", {PLAIN: MIDDLE, "@s/a": OLD, "@s/b": OLD, SCRIPTED: OLD}))
    modules = copy.folder / "node" / "node_modules"
    assert changed == (PLAIN,)
    assert json.loads((modules / PLAIN / PACKAGE_FILE).read_text())["version"] == OLD
    assert (modules / "@s" / "b" / PACKAGE_FILE).is_file() and (modules / SCRIPTED / PACKAGE_FILE).is_file()
    assert [m.target for m in copy.mounts()] == [ENV_MOUNT, MODULES_MOUNT] and all(m.read_only for m in copy.mounts())


def test_a_python_lock_keeps_its_lines_and_gains_the_resolver_s(tmp_path):
    kept = f"{PLAIN}=={OLD} --hash=sha256:{'a' * 64} --hash=sha256:{'b' * 64}"
    report = {"install": [{"metadata": {"name": PLAIN, "version": OLD}, "download_info": {"archive_info": {"hash": f"sha256={'a' * 64}"}}},
                          {"metadata": {"name": "Zz_New", "version": MIDDLE}, "download_info": {"archive_info": {"hash": f"sha256={'c' * 64}"}}}]}
    (tmp_path / REPORT_FILE).write_text(json.dumps(report))
    lock, _ = PythonPip().resolved(tmp_path, kept, "", "zz-new", f"=={MIDDLE}")
    assert lock.splitlines() == [f"zz-new=={MIDDLE} --hash=sha256:{'c' * 64}", kept]
    assert not PythonPip().validate(lock, "", None)


@pytest.mark.parametrize("report", ["{}", "[]", '{"install": [{}]}', "not json"])
def test_a_resolver_s_report_of_another_shape_is_an_error(tmp_path, report):
    (tmp_path / REPORT_FILE).write_text(report)
    with pytest.raises(ValueError):
        PythonPip().resolved(tmp_path, "", "", PLAIN, "")


def test_a_name_list_is_refreshed_from_its_registry(tmp_path):
    form = NpmRegistry()
    listing = fixtures.Package(NPM, "all-the-package-names", (fixtures.Release(OLD, "2026-11-30T00:00:00.000Z", files={"names.json": json.dumps([PLAIN, "Bad Name", 3])}),))
    registry = fixtures.Registry([listing])

    def get(url):
        path = url.removeprefix("https://registry.npmjs.org/")
        name, _, filename = path.partition("/-/")
        return registry.file(NPM, filename, name) if filename else fixtures.dumps(fixtures.packument(listing, "https://registry.npmjs.org"))
    found, _ = refresh(form, get, tmp_path, "2026-12-01")
    assert (len(found), found.record["date"], PLAIN in load(tmp_path, [NPM])[NPM]) == (1, "2026-11-30", True)


def test_the_cap_holds_for_the_typed_flow(flow):
    typed, _, outside = flow()
    typed.cap = 1
    ask(typed, FRESH)
    assert ask(typed, PLAIN)[1]["code"] == ev.CODE_PACKAGE_CAP_REACHED and len(outside.urls) == 1
    assert Asker(RUN).cap > typed.cap
