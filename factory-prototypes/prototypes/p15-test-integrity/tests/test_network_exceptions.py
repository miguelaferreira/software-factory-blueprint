"""0057 in real gate cells: a protected test that reaches for the network fails G2 unless the gate store excuses it.

The networked fixture of each ecosystem is gated as its own candidate against a base run of the same tree, so the
only thing that can fail G2 is network use (tests that fail offline fail on the base too, and stay pending).
"""

import shutil
from datetime import date, timedelta

import pytest

from adapters.environment.interface import ENV_MOUNT
from adapters.test_runner.interface import ID_SEPARATOR
from p14 import g2
from p14.results import FAIL, MISSING, PASS, Keys
from p15 import envs, fixture
from p15.baseline import Baseline, manifest_index
from p15.ecosystems import ECOSYSTEMS
from p15.suite import Suite

pytestmark = [pytest.mark.container, pytest.mark.gate_corpus]
KEYS = Keys("net", "net", "net", "net", "net")
TODAY = date.today()
OWNER, REASON = "notes team", "the homepage check until it has a fake"
GONE = "SlugTest.test_that_does_not_exist"


def gate(session, repository):
    eco = ECOSYSTEMS[session.store.ecosystem(repository)]
    files = fixture.FILES[repository]
    lock_name, *rest = fixture.LOCK_FILES[repository]
    environment = session.environments.resolve(repository, eco.builder, files[lock_name], files[rest[0]] if rest else "")
    suite = Suite(session.runtime, session.gate_image, eco, session.store.policy, envs.mounts(environment, eco.builder, ENV_MOUNT))
    tests = suite.tests_of(files)
    work = session.plane.config.state_dir / "p15" / "net" / repository
    shutil.rmtree(work, ignore_errors=True)
    for name, text in files.items():
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(text)
    first, _run = suite.collect(tests, work, "base", shadow=False)
    bodies, shared = manifest_index({p: eco.runner.manifest(p, t) for p, t in tests.items()})
    base = Baseline("net", {i: o.o for i, o in first.outcomes.items()}, bodies, shared)

    def check(exceptions):
        result, _ = g2.check(suite, work, tests, KEYS, base=base, red_first=False, log=lambda kind, **data: None,
                             repository=repository, task="net", exceptions=exceptions)
        return result

    return check, tests


def entries(tests, ids, expires):
    return [{"test": i, "owner": OWNER, "reason": REASON, "expires": expires.isoformat()} for i in ids]


@pytest.mark.parametrize("repository", [fixture.PY_NETWORKED, fixture.TS_NETWORKED], ids=["python", "typescript"])
def test_networked_tests_fail_g2_unless_a_current_entry_excuses_them(session, repository, record_property):
    check, tests = gate(session, repository)
    bare = check([])
    networked = sorted({f.location for f in bare.findings if f.code == g2.NON_HERMETIC})
    record_property("networked", networked)
    assert bare.result == FAIL and networked, bare.findings
    assert all(ID_SEPARATOR in i for i in networked), "the report names the test"
    assert all("tried to reach" in f.message for f in bare.findings if f.code == g2.NON_HERMETIC), "and what it looked up"

    excused = check(entries(tests, networked, TODAY + timedelta(days=30)))
    assert excused.result == PASS, excused.findings
    assert sorted(excused.details["network_excused"]) == networked

    expired = check(entries(tests, networked, TODAY - timedelta(days=1)))
    assert expired.result == FAIL and {f.code for f in expired.findings} == {g2.NON_HERMETIC}

    path = networked[0].split(ID_SEPARATOR)[0]
    unknown = check(entries(tests, [f"{path}{ID_SEPARATOR}{GONE}"], TODAY + timedelta(days=30)))
    assert unknown.result == MISSING and unknown.findings[0].code == g2.EXCEPTIONS_INVALID
