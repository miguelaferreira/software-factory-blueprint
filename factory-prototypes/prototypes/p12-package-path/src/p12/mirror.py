"""The registry mirror (Z1; 0138): one verdict decides what metadata shows and which archives are served.

The broker calls `get` for every request below its two package prefixes. The clock, the rules and the upstream are
inputs, so the live service, a replay at a past date and the tests run the same class.
"""

from __future__ import annotations

import datetime as dt
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from adapters.registry.interface import ASK_ARCHIVE, ASK_METADATA, PackageFacts, RegistryFormat, Unreadable
from factory import events as ev
from p12.catalogue import MARK_APPROVED, MARK_FAST_PATH, MARK_MALICIOUS, MARK_WITHDRAWN, Catalogue
from p12.rules import EVERY_VERSION, Known, Popular, Rules, Verdict, judge_all, judge_direct, name_codes
from p12.upstream import NotThere, Unavailable

CAP_TYPED, CAP_PACKAGE_MANAGER = 5, 300  # names per task that may cause an outside request (guesses, 0140 point 4)
NO_LIMIT = 1_000_000_000
NOTICE = "npm-notice"  # npm prints this response header to its user, also when an install succeeds
MESSAGES = {
    ev.CODE_NAME_RESERVED: "this name is reserved for the operator's own packages",
    ev.CODE_NAME_NOT_ON_REGISTRY: "no package of this name is on the registry",
    ev.CODE_KNOWN_MALICIOUS: "reported as malicious",
    ev.CODE_VERSION_WITHDRAWN: "this version was withdrawn",
    ev.CODE_NAME_HISTORY_SHORT: "this package is too new to be used here",
    ev.CODE_NAME_RESEMBLES_POPULAR: "this name looks like a more widely used package",
    ev.CODE_INSTALL_SCRIPT: "this package runs a script when it is installed",
    ev.CODE_NO_BUILT_PACKAGE: "this package has no built archive for this platform",
    ev.CODE_COOLDOWN_ACTIVE: "this version is too recent to be used here",
    ev.CODE_NEW_TO_REPOSITORY: "an operator has to approve this package first",
    ev.CODE_NAME_NOT_WIDELY_USED: "few others use this package, so it is not added; go on without it: use what the repository has or write the code",
    ev.CODE_NAME_NOT_VALID: "not a request the mirror serves",
    ev.CODE_PACKAGE_CAP_REACHED: "this task has asked for too many different packages",
    ev.CODE_ARCHIVE_HASH_MISMATCH: "the archive is not the one the registry describes",
    ev.CODE_VERSION_NOT_FOUND: "no such version",
    ev.CODE_RANGE_NOT_VALID: "not a plain version range",
    ev.CODE_NEED_NOT_STATED: "a new package needs both answers: --need, what it has to do for this task, and --instead, why the standard library, "
                             "a package the repository has or code written here will not do",
    ev.CODE_RESOLUTION_FAILED: "no admitted set of versions fits together with what the repository has",
    ev.CODE_REFUSED_BY_OPERATOR: "an operator refused this package",
    ev.CODE_TASK_PARKED: "an earlier request of this task waits for an operator; stop here",
    ev.CODE_REGISTRY_UNAVAILABLE: "the registry gave no usable answer; this is not a refusal, try once more",
}


@dataclass(frozen=True)
class Asker:
    """Who asks: a run and how many new names it may cause outside requests for."""
    run: str
    cap: int = CAP_PACKAGE_MANAGER


@dataclass(frozen=True)
class Answer:
    status: int
    body: bytes
    content_type: str
    headers: dict[str, str] = field(default_factory=dict)
    code: str = ""


@dataclass(frozen=True)
class Decision:
    """The answer about one name and range, for the typed flow and the measurements."""
    status: str
    code: str = ""
    version: str = ""
    alternative: str = ""


class _Refused(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class Mirror:
    def __init__(self, formats: list[RegistryFormat], upstream, catalogue: Catalogue, names: dict[str, object],
                 popular: dict[str, list[str]] | None = None, rules: Rules = Rules(),
                 clock: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.timezone.utc),
                 log: Callable[..., None] = lambda kind, **data: None):
        self.formats = {f.ecosystem: f for f in formats}
        self.upstream, self.catalogue, self.names, self.rules, self.clock, self.log = upstream, catalogue, names, rules, clock, log
        self.popular = {e: Popular((popular or {}).get(e, [])[:rules.popular_top], rules.affixes) for e in self.formats}
        self.widely_used = {e: frozenset((popular or {}).get(e, ())) for e in self.formats}
        self._spent: dict[str, set[tuple[str, str]]] = {}
        self._lock = threading.Lock()

    # -- what is known about a name ----------------------------------------------------------------------------------

    def known(self, ecosystem: str, name: str) -> Known:
        def marks(kind: str) -> frozenset[str]:
            return self.catalogue.marks(ecosystem, name, kind)
        approved = marks(MARK_APPROVED)
        return Known(name in self.names[ecosystem], marks(MARK_MALICIOUS), marks(MARK_WITHDRAWN), EVERY_VERSION in approved or f"{ecosystem}:{name}" in self.rules.allow_names,
                     name in self.widely_used[ecosystem], approved - {EVERY_VERSION}, marks(MARK_FAST_PATH), self.popular[ecosystem])

    def _document(self, ecosystem: str, name: str, asker: Asker) -> tuple[bytes, PackageFacts, Known]:
        """The registry's document for a name that may be asked about; raises _Refused before anything leaves."""
        known, form = self.known(ecosystem, name), self.formats[ecosystem]
        if codes := name_codes(ecosystem, name, self.rules, known):
            raise _Refused(codes[0])
        url = form.metadata_url(name)
        if not getattr(self.upstream, "fresh", lambda u: False)(url):
            with self._lock:
                spent = self._spent.setdefault(asker.run, set())
                if (ecosystem, name) not in spent and len(spent) >= asker.cap:
                    raise _Refused(ev.CODE_PACKAGE_CAP_REACHED)
                spent.add((ecosystem, name))
            self.log(ev.KIND_PACKAGE_ASKED_OUTSIDE, run=asker.run, ecosystem=ecosystem, name=name)
        try:
            document = self.upstream.get(url)
            return document, form.facts(name, document), known
        except NotThere as error:
            raise _Refused(ev.CODE_NAME_NOT_ON_REGISTRY) from error
        except (Unavailable, Unreadable) as error:
            raise _Refused(ev.CODE_REGISTRY_UNAVAILABLE) from error

    def verdicts(self, facts: PackageFacts, known: Known) -> dict[str, Verdict]:
        """A verdict for every release there is now, stored in the catalogue as it is made. It is stored for each of the
        version's archives: an honest lock can list them all, although only the ones built for the cell are served."""
        now = self.clock()
        found = judge_all(facts, self.rules, known, now)
        self.catalogue.put(facts.ecosystem, facts.name,
                           [(v, [a.hash for a in facts.releases[v].archives if a.hash], d) for v, d in found.items()],
                           self.rules.digest, now.isoformat(timespec="seconds"))
        return found

    # -- answers -----------------------------------------------------------------------------------------------------

    def get(self, ecosystem: str, path: str, asker: Asker) -> Answer:
        form = self.formats[ecosystem]
        ask = form.parse_path(path)
        if ask is None:
            return self._refusal(form, "", ev.CODE_NAME_NOT_VALID, asker, "")
        try:
            document, facts, known = self._document(ecosystem, ask.name, asker)
            if ask.kind == ASK_METADATA:
                return self._metadata(form, document, facts, known, asker)
            return self._archive(form, ask, facts, known, asker)
        except _Refused as refused:
            return self._refusal(form, ask.name, refused.code, asker, "")

    def _metadata(self, form: RegistryFormat, document: bytes, facts: PackageFacts, known: Known, asker: Asker) -> Answer:
        verdicts = self.verdicts(facts, known)
        admitted = frozenset(v for v, d in verdicts.items() if d.status == ev.ADMITTED)
        if not admitted:
            newest = max(verdicts, key=form.order, default="")
            code = verdicts[newest].code if newest else ev.CODE_NAME_NOT_ON_REGISTRY
            return self._refusal(form, facts.name, code, asker, verdicts[newest].resembles if newest else "")
        body, content_type = form.serve(document, facts, admitted)
        held = {v: d.code for v, d in verdicts.items() if v not in admitted}
        headers, newest_held = {}, ""
        best = self._newest(form, facts, admitted)
        above = [v for v in held if form.order(v) > form.order(best) and not facts.releases[v].prerelease]
        if above:
            newest = max(above, key=form.order)
            newest_held = held[newest]
            headers = {NOTICE: f"{facts.name} {newest} is not available ({newest_held}); newest available: {best}",
                       "Cache-Control": "no-store"}  # npm keeps the notice of a cacheable answer to itself
        self.log(ev.KIND_PACKAGE_SERVED, run=asker.run, ecosystem=form.ecosystem, name=facts.name, held_back=len(held),
                 newest_held=newest_held)
        return Answer(200, body, content_type, headers)

    def _archive(self, form: RegistryFormat, ask, facts: PackageFacts, known: Known, asker: Asker) -> Answer:
        verdicts = self.verdicts(facts, known)
        found = [(facts.releases[v], a) for v in verdicts for a in facts.releases[v].archives if a.filename == ask.filename]
        if not found:
            raise _Refused(ev.CODE_VERSION_NOT_FOUND)
        release, archive = found[0]
        verdict = verdicts[release.version]
        if verdict.status != ev.ADMITTED:
            return self._refusal(form, facts.name, verdict.code, asker, self.alternative(form, facts, known, verdict, ""))
        if not archive.built:
            raise _Refused(ev.CODE_NO_BUILT_PACKAGE)
        try:
            data = self.upstream.get(archive.url)
            if form.archive_hash(data) != archive.hash:
                raise _Refused(ev.CODE_ARCHIVE_HASH_MISMATCH)
            inside = form.archive_facts(data)
            if inside.install_script and not release.install_script and facts.name not in self.rules.allow_scripts \
                    and release.version not in known.approved_versions:
                # The registry's document said nothing of a script the archive has: the archive's word counts.
                self.catalogue.withdraw(form.ecosystem, facts.name, release.version, ev.CODE_INSTALL_SCRIPT, self.clock().isoformat())
                raise _Refused(ev.CODE_INSTALL_SCRIPT)
            body = data if ask.kind == ASK_ARCHIVE else form.archive_metadata(data)
        except NotThere as error:
            raise _Refused(ev.CODE_VERSION_NOT_FOUND) from error
        except (Unavailable, Unreadable) as error:
            raise _Refused(ev.CODE_REGISTRY_UNAVAILABLE) from error
        self.log(ev.KIND_PACKAGE_SERVED, run=asker.run, ecosystem=form.ecosystem, name=facts.name, version=release.version, bytes=len(body))
        return Answer(200, body, "application/octet-stream")

    def _refusal(self, form: RegistryFormat, name: str, code: str, asker: Asker, alternative: str) -> Answer:
        self.log(ev.KIND_PACKAGE_REFUSED, run=asker.run, ecosystem=form.ecosystem, name=name, refusal=code)
        text = MESSAGES[code] + (f"; use {alternative}" if alternative else "")
        status = {ev.CODE_REGISTRY_UNAVAILABLE: 503, ev.CODE_NAME_NOT_ON_REGISTRY: 404, ev.CODE_VERSION_NOT_FOUND: 404}.get(code, 403)
        return Answer(status, form.refusal(code, text), "application/json", {NOTICE: f"{code}: {text}"}, code)

    # -- alternatives and direct requests ----------------------------------------------------------------------------

    def _newest(self, form: RegistryFormat, facts: PackageFacts, versions) -> str:
        final = [v for v in versions if not facts.releases[v].prerelease] or list(versions)
        return max(final, key=form.order, default="")

    def alternative(self, form: RegistryFormat, facts: PackageFacts, known: Known, verdict: Verdict, wanted: str) -> str:
        if verdict.code == ev.CODE_NAME_RESEMBLES_POPULAR:
            return verdict.resembles
        if verdict.code not in (ev.CODE_INSTALL_SCRIPT, ev.CODE_NO_BUILT_PACKAGE, ev.CODE_COOLDOWN_ACTIVE):
            return ""
        admitted = [v for v, d in self.verdicts(facts, known).items() if d.status == ev.ADMITTED]
        return self._newest(form, facts, [v for v in admitted if form.in_range(v, wanted)] or admitted)

    def facts(self, ecosystem: str, name: str) -> tuple[PackageFacts, str]:
        """(facts, the more-used name this one looks like) for a name that was judged already. For the operator's card."""
        form = self.formats[ecosystem]
        return form.facts(name, self.upstream.get(form.metadata_url(name))), self.popular[ecosystem].resembled(name)

    def verdict(self, ecosystem: str, name: str, version: str) -> Verdict:
        """The verdict for one version now; it is stored. A version the registry doesn't have is refused."""
        facts, _ = self.facts(ecosystem, name)
        return self.verdicts(facts, self.known(ecosystem, name)).get(version, Verdict(ev.REFUSED, (ev.CODE_VERSION_NOT_FOUND,)))

    def admit_lock(self, ecosystem: str, names: list[str], asker: Asker) -> None:
        """Fills the catalogue for a lock the operator's own repository already carries, so that G0 has verdicts to read."""
        for name in sorted(set(names)):
            try:
                _, facts, known = self._document(ecosystem, name, asker)
            except _Refused as refused:
                self.log(ev.KIND_PACKAGE_REFUSED, run=asker.run, ecosystem=ecosystem, name=name, refusal=refused.code)
                continue
            self.verdicts(facts, known)

    def decide(self, ecosystem: str, name: str, wanted: str, asker: Asker, in_repository: bool = False,
               in_factory: bool = False) -> Decision:
        """Rules 1 to 10 for a direct name and range."""
        form = self.formats[ecosystem]
        name = form.normalise(name)
        if not form.name_ok(name):
            return Decision(ev.REFUSED, ev.CODE_NAME_NOT_VALID)
        try:
            _, facts, known = self._document(ecosystem, name, asker)
        except _Refused as refused:
            return Decision(ev.REFUSED, refused.code)
        verdicts = self.verdicts(facts, known)
        fitting = [v for v in verdicts if form.in_range(v, wanted)]
        if not fitting:
            return Decision(ev.REFUSED, ev.CODE_VERSION_NOT_FOUND,
                            alternative=self._newest(form, facts, [v for v, d in verdicts.items() if d.status == ev.ADMITTED]))
        admitted = [v for v in fitting if verdicts[v].status == ev.ADMITTED]
        if not admitted:
            newest = self._newest(form, facts, fitting)
            return Decision(ev.REFUSED, verdicts[newest].code, newest, self.alternative(form, facts, known, verdicts[newest], wanted))
        direct = judge_direct(name, self.rules, known, in_repository, in_factory)
        return Decision(direct.status, direct.code, self._newest(form, facts, admitted))
