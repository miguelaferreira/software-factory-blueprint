"""M4: real manifests resolved by real package managers through the mirror, at four past dates, with four cooldowns.

    python trees.py resolve     # resumes; writes what each run resolved to under `.factory/p12/`
    python trees.py             # the measurement, from what was resolved

A project is a published package with at least eight direct dependencies on every date; its manifest on a date is the
one of its newest release then, development dependencies included on npm. Only the cooldown differs between runs: the
other rules are off here (M6 and M9 measure them), except the feed's malware reports, which are always on.
"""

from __future__ import annotations

import datetime as dt
import functools
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from common import ECOSYSTEMS, NPM, PYPI, SNAPSHOT, documents, finish, popular, share, spread

from adapters.registry.interface import ASK_ARCHIVE_METADATA, Unreadable
from factory import events as ev
from p12 import lists, service
from p12.catalogue import MARK_MALICIOUS, Catalogue
from p12.mirror import NO_LIMIT, Answer, Asker, Mirror
from p12.rules import Rules, instant
from p12.snapshot import inputs
from p12.upstream import NotThere, Unavailable

DATES = ("2026-03-15T00:00:00+00:00", "2026-06-15T00:00:00+00:00", "2026-09-15T00:00:00+00:00", "2026-12-01T00:00:00+00:00")
COOLDOWNS = (0, 3, 7, 14)
PER_ECOSYSTEM, MIN_DIRECT, SEED = 12, 8, "p12-m4"
RESOLVED, PROJECTS = SNAPSHOT / "m4-resolved.json", SNAPSHOT / "m4-projects.json"
PLAIN_NPM = re.compile(r"[0-9^~<>=|*x.\s-][0-9A-Za-z^~<>=|*.+\s-]*")
REQUIREMENT = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*\(?([^;)]*)\)?")
MISSING = {NPM: re.compile(r"No matching version found for ((?:@[a-z0-9._-]+/)?[A-Za-z0-9._-]+@[^\s]{1,60}?)\.?\s"),
           PYPI: re.compile(r"(?:there (?:is|are) no versions? of|[Oo]nly) ([a-z0-9][a-z0-9.-]*(?:\[[^\]]*\])?[<>=!~][^\s]{1,60})")}
WORKERS, OUTSIDE_AT_ONCE = 8, 4
ASKER = Asker("m4", NO_LIMIT)
FORMS = {f.ecosystem: f for f in service.formats()}
UV_PLATFORM, PYTHON = "aarch64-manylinux_2_36", "3.11"
NPM_FIELDS = ("dependencies", "devDependencies")


class Every(tuple):
    """An allow list with everything on it."""

    def __contains__(self, name: object) -> bool:
        return True


def slim(ecosystem: str, name: str, document: bytes) -> bytes:
    """The document with only what the mirror reads and serves, so that hundreds of runs don't parse megabytes."""
    if ecosystem == NPM:
        form = FORMS[NPM]
        facts = form.facts(name, document)
        return form.serve(document, facts, frozenset(facts.releases))[0]
    doc = json.loads(document)
    keep = ("filename", "url", "digests", "upload_time_iso_8601", "yanked", "requires_python", "size")
    return json.dumps({"info": {k: (doc.get("info") or {}).get(k) for k in ("name", "version", "project_urls", "requires_dist")},
                       "releases": {v: [{k: r.get(k) for k in keep} for r in rows] for v, rows in (doc.get("releases") or {}).items()}}).encode()


class Slim:
    """Slimmed documents kept in memory in front of the snapshot's own copy."""

    def __init__(self, inner):
        self.inner, self.gate = inner, threading.Semaphore(OUTSIDE_AT_ONCE)
        self.kept: dict[str, bytes] = {}

    def get(self, url: str) -> bytes:
        if url in self.kept:
            return self.kept[url]
        with self.gate:
            data = self.inner.get(url)
        for ecosystem, form in FORMS.items():
            match = re.fullmatch(re.escape(form.metadata_url("NAME")).replace("NAME", "([^/]+)"), url)
            if match:
                data = slim(ecosystem, match[1].replace("%2F", "/").replace("%2f", "/"), data)
                self.kept[url] = data
        return data


def facts_of(ecosystem: str, name: str, get):
    form = FORMS[ecosystem]
    try:
        return form.facts(name, get(form.metadata_url(name)))
    except (NotThere, Unavailable, Unreadable):
        return None


class Reported(Catalogue):
    """The feed's reports, shared by every replayed mirror; verdicts aren't kept."""

    def __init__(self):
        super().__init__()
        self.reported: dict[tuple[str, str], set[str]] = {}
        with service.REPORTED.open() as rows:
            for ecosystem, name, version, _ in map(json.loads, rows):
                self.reported.setdefault((ecosystem, name), set()).add(version)

    def put(self, *args, **kwargs) -> None:
        pass

    def marks(self, ecosystem: str, name: str, kind: str) -> frozenset[str]:
        return frozenset(self.reported.get((ecosystem, name), ())) if kind == MARK_MALICIOUS else frozenset()


class Replay(Mirror):
    """Serves the registry's own copy of a wheel's dependency list: a resolution needs no wheel."""

    def _archive(self, form, ask, facts, known, asker) -> Answer:
        if ask.kind == ASK_ARCHIVE_METADATA:
            verdicts = self.verdicts(facts, known)
            for version, verdict in verdicts.items():
                for archive in facts.releases[version].built:
                    if archive.filename == ask.filename and verdict.status == ev.ADMITTED:
                        try:
                            return Answer(200, self.upstream.get(archive.url + ".metadata"), "application/octet-stream")
                        except (NotThere, Unavailable):
                            break
        return super()._archive(form, ask, facts, known, asker)


def replay_rules(cooldown: float) -> Rules:
    return Rules(cooldown_days=cooldown, history_days=0, min_releases=0, similarity=False, allow_scripts=Every(), allow_source=Every())


@functools.cache
def mirrors():
    """(one mirror per date and cooldown, the port that serves them all, how to get a port for one). Made once in each worker process."""
    upstream, catalogue, names = Slim(documents()), Reported(), lists.load(service.STATE / "names", list(ECOSYSTEMS))
    found = {(d, c): Replay(service.formats(), upstream, catalogue, names, rules=replay_rules(c), clock=functools.partial(dt.datetime.fromisoformat, d))
             for d in DATES for c in COOLDOWNS}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        fixed = ""  # what a server for one mirror puts before every path

        def do_GET(self):
            _, date, cooldown, ecosystem, path = (self.fixed + self.path).split("/", 4)
            answer = found[DATES[int(date)], int(cooldown)].get(ecosystem, path, ASKER)
            self.send_response(answer.status)
            self.send_header("Content-Type", answer.content_type)
            self.send_header("Content-Length", str(len(answer.body)))
            self.end_headers()
            self.wfile.write(answer.body)

        def log_message(self, *args):
            pass

    def serve(fixed: str = "") -> int:
        server = ThreadingHTTPServer(("127.0.0.1", 0), type("Fixed", (Handler,), {"fixed": fixed}))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server.server_port
    return found, serve(), functools.cache(serve)


def npm_registry(date: str, cooldown: float) -> str:
    """One mirror at the root of its own port: npm asks for an archive at the registry's host and drops a path before it."""
    return f"http://127.0.0.1:{mirrors()[2](f'/{DATES.index(date)}/{cooldown}/{NPM}')}/"


# -- the projects --------------------------------------------------------------------------------------------------------

def manifest(ecosystem: str, name: str, date: str, get) -> tuple[str, dict[str, str], int]:
    """(version, direct dependencies as name -> range, how many entries were left out because they aren't plain)."""
    form = FORMS[ecosystem]
    document = get(form.metadata_url(name))
    facts = form.facts(name, document)
    there = [r for r in facts.releases.values() if r.published and instant(r.published) <= instant(date) and not r.prerelease and not r.removed]
    if not there:
        return "", {}, 0
    version = max(there, key=lambda r: form.order(r.version)).version
    found, left_out = {}, 0
    if ecosystem == NPM:
        body = json.loads(document)["versions"][version]
        for field in NPM_FIELDS:
            for key, wanted in (body.get(field) or {}).items():
                if form.name_ok(key) and isinstance(wanted, str) and PLAIN_NPM.fullmatch(wanted):
                    found[key] = wanted
                else:
                    left_out += 1
        return version, found, left_out
    info = json.loads(get(f"https://pypi.org/pypi/{name}/{version}/json")).get("info") or {}
    for line in info.get("requires_dist") or []:
        match = REQUIREMENT.match(line)
        if not match or "@" in line:
            left_out += 1
        elif ";" not in line:  # an extra's or another platform's requirement is not part of a plain install
            found[form.normalise(match[1])] = (match[2] or "") + match[3].strip()
    return version, found, left_out


def choose() -> list[dict]:
    """Twelve projects per ecosystem, drawn at random from the five thousand most used."""
    if PROJECTS.is_file():
        return json.loads(PROJECTS.read_text())
    get, found, reported = documents().get, [], Reported()
    for ecosystem in ECOSYSTEMS:
        names = popular()[ecosystem][:5000]
        random.Random(SEED + ecosystem).shuffle(names)
        kept, i = [], 0

        def one(name: str) -> dict:
            if name.startswith("@types/") or reported.marks(ecosystem, name, MARK_MALICIOUS):
                return {}
            try:
                rows = {d: manifest(ecosystem, name, d, get) for d in DATES}
            except (NotThere, Unavailable, Unreadable, KeyError, ValueError):
                return {}
            return {"ecosystem": ecosystem, "name": name, "manifests": {d: {"version": v, "direct": m, "left_out": x} for d, (v, m, x) in rows.items()}} \
                if all(len(m) >= MIN_DIRECT for _, m, _ in rows.values()) else {}
        with ThreadPoolExecutor(OUTSIDE_AT_ONCE) as pool:
            while len(kept) < PER_ECOSYSTEM:
                kept += [r for r in pool.map(one, names[i:i + 16]) if r]
                i += 16
        found += [r | {"drawn": i} for r in kept[:PER_ECOSYSTEM]]
    PROJECTS.write_text(json.dumps(found))
    return found


# -- one resolution ------------------------------------------------------------------------------------------------------

# A package may name a dependency at a git host, and a client then fetches it from there, past any mirror. The clients that
# resolve on this machine can therefore reach its loopback only: no other address, no resolver, no agent's socket.
GIT_FAILED, OUTSIDE = "128", "from-outside-the-registry"  # npm reports git's own exit code (0149)
LOOPBACK_ONLY = ("/usr/bin/sandbox-exec", "-p", '(version 1)(allow default)(deny network*)(allow network* (remote ip "localhost:*"))')


def run(argv: list[str], cwd: Path, **env: str) -> tuple[int, str]:
    base = {"PATH": os.environ["PATH"], "HOME": str(cwd), "LANG": "C.UTF-8", "CI": "1"}
    try:
        done = subprocess.run([*LOOPBACK_ONLY, *argv], cwd=cwd, env=base | env, capture_output=True, text=True, timeout=300)
        return done.returncode, (done.stdout + done.stderr)
    except subprocess.TimeoutExpired:
        return 124, "timeout"


def resolve(job: tuple[str, str, str, int, dict[str, str]]) -> dict:
    ecosystem, name, date, cooldown, direct = job
    _, port, _ = mirrors()
    base = f"http://127.0.0.1:{port}/{DATES.index(date)}/{cooldown}/{ecosystem}"
    row = {"ecosystem": ecosystem, "project": name, "date": date, "cooldown": cooldown, "direct": len(direct), "packages": {}, "reason": "", "missing": ""}
    folder = Path(tempfile.mkdtemp())
    try:
        if ecosystem == NPM:
            (folder / "package.json").write_text(json.dumps({"name": "m4-project", "version": "1.0.0", "dependencies": direct}))
            code, text = run(["npm", "install", "--package-lock-only", "--ignore-scripts", "--no-audit", "--no-fund", "--os=linux", "--cpu=arm64", "--libc=glibc"],
                             folder, npm_config_registry=npm_registry(date, cooldown), npm_config_cache=str(folder / ".cache"), npm_config_update_notifier="false",
                             npm_config_fetch_retries="0")
            if code == 0:
                for path, entry in json.loads((folder / "package-lock.json").read_text())["packages"].items():
                    if path and "version" in entry:
                        row["packages"].setdefault(entry.get("name") or path.rpartition("node_modules/")[2], []).append(entry["version"])
            reason = re.search(r"npm (?:error|ERR!) code (\w+)", text)
            if reason and reason[1] == GIT_FAILED:
                reason = re.match("(.*)", OUTSIDE)
        else:
            (folder / "in.txt").write_text("".join(f"{k}{v}\n" for k, v in direct.items()))
            code, text = run(["uv", "pip", "compile", "in.txt", "--index-url", f"{base}/simple/", "--only-binary", ":all:", "--python-version", PYTHON,
                              "--python-platform", UV_PLATFORM, "--no-header", "--no-annotate", "--cache-dir", str(folder / ".cache"), "--python", sys.executable],
                             folder, UV_NO_CONFIG="1", UV_PYTHON_DOWNLOADS="never", UV_CONCURRENT_DOWNLOADS="4")
            if code == 0:
                for line in text.splitlines():
                    if match := re.match(r"([a-z0-9][a-z0-9.-]*)(?:\[[^\]]*\])?==(\S+)", line):
                        row["packages"].setdefault(FORMS[PYPI].normalise(match[1]), []).append(match[2])
            reason = re.search(r"(No solution found|Failed to fetch|Failed to download|timeout)", text)
        if code:
            row["reason"] = reason[1] if reason else f"exit {code}"
            missing = MISSING[ecosystem].search(text)
            row["missing"] = missing[1] if missing else ""  # a requirement: name and range, checked against a pattern
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return row


def resolve_all() -> int:
    projects = choose()
    have = {(r["ecosystem"], r["project"], r["date"], r["cooldown"]): r for r in (json.loads(RESOLVED.read_text()) if RESOLVED.is_file() else [])}
    jobs = [(p["ecosystem"], p["name"], d, c, p["manifests"][d]["direct"]) for p in projects for c in COOLDOWNS for d in DATES]
    jobs = [j for j in jobs if j[:4] not in have or "missing" not in have[j[:4]] and have[j[:4]]["reason"] in ("ETARGET", "No solution found") or have[j[:4]]["reason"].startswith(("Failed", "timeout", "E5", "ETIMEDOUT", "ECONN"))]
    jobs.sort(key=lambda j: j[3])
    with ProcessPoolExecutor(WORKERS) as pool:
        for i, row in enumerate(pool.map(resolve, jobs)):
            have[row["ecosystem"], row["project"], row["date"], row["cooldown"]] = row
            if i % 16 == 15 or i == len(jobs) - 1:
                RESOLVED.write_text(json.dumps(list(have.values())))
    print(len(have), "resolutions;", Counter((r["ecosystem"], r["cooldown"], r["reason"] or "ok") for r in have.values()))
    return 0


# -- the measurement -----------------------------------------------------------------------------------------------------

TOGETHER_DAYS = 2.0  # a pin released this close to the project itself is a sibling from the same release


def newest(form, facts, wanted: str, now: dt.datetime, cooldown: float = 0) -> str:
    """The newest release in a range that was at least `cooldown` days old, judged the way the mirror picks one."""
    fits = [r.version for r in facts.releases.values() if r.published and not r.removed and (r.built or form.ecosystem == NPM)
            and (now - instant(r.published)).total_seconds() >= cooldown * 86400 and form.in_range(r.version, wanted)]
    final = [v for v in fits if not facts.releases[v].prerelease] or fits
    return max(final, key=form.order, default="")


def released_together(project: dict, date: str, name: str, get) -> bool:
    """Whether the version the project's manifest needs of `name` came out with the project's own release."""
    form, mine = FORMS[project["ecosystem"]], project["manifests"][date]
    own, other = (facts_of(form.ecosystem, n, get) for n in (project["name"], name))
    if not own or not other or name not in mine["direct"]:
        return False
    version = newest(form, other, re.sub(r"^\[[^\]]*\]", "", mine["direct"][name]), instant(date))
    return bool(version) and abs((instant(other.releases[version].published) - instant(own.releases[mine["version"]].published)).total_seconds()) <= TOGETHER_DAYS * 86400


def one_by_one(projects: list[dict], ecosystem: str, get) -> dict:
    """Each direct requirement as if it were asked for alone, the way an agent adds a package: is there an admitted
    version in its range? Requirements that nothing satisfied without a cooldown are left out."""
    form, asked = FORMS[ecosystem], []
    for project in (p for p in projects if p["ecosystem"] == ecosystem):
        for date, manifest_ in project["manifests"].items():
            for name, wanted in manifest_["direct"].items():
                facts, plain = facts_of(ecosystem, name, get), re.sub(r"^\[[^\]]*\]", "", wanted)
                if facts and newest(form, facts, plain, instant(date)):
                    asked.append((project, date, name, plain, facts))
    found = {}
    for cooldown in COOLDOWNS[1:]:
        failed = [(p, d, n) for p, d, n, w, f in asked if not newest(form, f, w, instant(d), cooldown)]
        siblings = sum(released_together(p, d, n, get) for p, d, n in failed)
        found[str(cooldown)] = {"no_admitted_version": share(len(failed), len(asked)), "of_these_released_with_the_project": siblings,
                                "without_those": share(len(failed) - siblings, len(asked) - siblings)}
    return found


def measure() -> dict:
    rows = {(r["ecosystem"], r["project"], r["date"], r["cooldown"]): r for r in json.loads(RESOLVED.read_text())}
    get, result = Slim(documents()).get, {}
    projects = choose()
    by_name = {(p["ecosystem"], p["name"]): p for p in projects}
    for ecosystem in ECOSYSTEMS:
        published: dict[str, dict[str, str]] = {}

        def when(name: str, version: str) -> str:
            if name not in published:
                facts = facts_of(ecosystem, name, get)
                published[name] = {v: r.published for v, r in facts.releases.items()} if facts else {}
            return published[name].get(version, "")
        mine = {k: r for k, r in rows.items() if k[0] == ecosystem}
        plain = {k[1:3]: r for k, r in mine.items() if k[3] == 0 and not r["reason"]}
        found = {"runs": len(mine), "resolved_without_a_cooldown": share(len(plain), sum(k[3] == 0 for k in mine)), "tree_size": spread([len(r["packages"]) for r in plain.values()]),
                 "names": len({n for r in mine.values() for n in r["packages"]}),
                 "do_not_resolve_without_a_cooldown": dict(Counter(r["reason"] for k, r in mine.items() if k[3] == 0 and r["reason"])), "by_cooldown": {}}
        for cooldown in COOLDOWNS[1:]:
            both = [(before, mine[(ecosystem, *k, cooldown)]) for k, before in plain.items()]
            fine = [(a, b) for a, b in both if not b["reason"]]
            held, behind, compared, packages_changed = 0, [], 0, []
            for a, b in fine:
                changed = 0
                for name in set(a["packages"]) & set(b["packages"]):
                    compared += 1
                    new, old = (max(r["packages"][name], key=FORMS[ecosystem].order) for r in (a, b))
                    if new != old and when(name, new) and when(name, old):
                        changed += 1
                        behind.append((instant(when(name, new)) - instant(when(name, old))).total_seconds() / 86400)
                held += changed
                packages_changed.append(changed)
            found["by_cooldown"][str(cooldown)] = {
                "failed_because_of_it": share(len(both) - len(fine), len(both)), "reasons": dict(Counter(b["reason"] for _, b in both if b["reason"])),
                "projects_that_failed": len({b["project"] for _, b in both if b["reason"]}),
                "of_these_on_a_package_released_with_the_project": sum(released_together(
                    by_name[ecosystem, b["project"]], b["date"], re.split(r"(?<=.)@|[\[<>=!~]", b["missing"])[0], get) for _, b in both if b["reason"]), "versions_held_back": share(held, compared),
                "held_back_per_tree": spread(packages_changed), "days_behind": spread(behind)}
        result[ecosystem] = found | {"one_requirement_at_a_time": one_by_one(projects, ecosystem, get)}
    result["clients"] = {"npm": run(["npm", "--version"], Path("/"))[1].strip(), "uv": run(["uv", "--version"], Path("/"))[1].strip()}
    result["note"] = "a run that also fails with no cooldown is left out: it says nothing about the cooldown"
    return result


if __name__ == "__main__":
    if sys.argv[1:] == ["resolve"]:
        sys.exit(resolve_all())
    sys.exit(finish("m4-replayed-resolutions", measure(), inputs=inputs(RESOLVED, PROJECTS)))
