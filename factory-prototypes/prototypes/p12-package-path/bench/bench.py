"""M1: who stops a young version? Runs inside the bench container; everything it talks to is on the container's loopback.

`cooled` has 1.0.0 (400 days old), 1.1.0 (200 days) and 1.2.0 (2 days). Each client is asked for 1.2.0 by range, by
exact version, through a lock file that already names it, and by its archive's address, with a cooldown of 7 days set
in the client, or with no client setting and a mirror in front. The outcome is read from what was installed.
"""

import concurrent.futures as cf
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testregistry import NPM, PYPI, Package, Registry, Release, artifact, integrity, serve  # noqa: E402

NAME, OLD, YOUNG = "cooled", "1.1.0", "1.2.0"
DAYS = 7
PRODUCT_PORT, CACHED_PORT = 4873, 4874
NPM12, NPM10 = "/opt/npm12/node_modules/.bin/npm", "/opt/npm10/node_modules/.bin/npm"
# With install scripts off the package has no launcher, so the bench starts the platform binary itself.
PNPM, PRODUCT = "/opt/pnpm/node_modules/@pnpm/exe.linux-arm64/pnpm", "/opt/verdaccio/node_modules/.bin/verdaccio"
PIP26, PIP23, UV = ["/opt/pip26/bin/python", "-m", "pip"], ["/opt/pip23/bin/python", "-m", "pip"], "/opt/pip26/bin/uv"
RANGE, EXACT, LOCK, LOCK_LOOSE, URL = "range", "exact", "lock-strict", "lock-loose", "archive-url"


def ago(days):
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def packages():
    def releases(eco):
        files = (lambda v: {}) if eco == NPM else (lambda v: {f"{NAME}/__init__.py": f'VERSION = "{v}"\n'})
        return tuple(Release(v, ago(d), files(v)) for v, d in (("1.0.0", 400), (OLD, 200), (YOUNG, 2)))
    return [Package(NPM, NAME, releases(NPM), "bench fixture"), Package(PYPI, NAME, releases(PYPI), "bench fixture")]


PACKAGES = packages()


def archive(eco):
    package = next(p for p in PACKAGES if p.ecosystem == eco)
    return artifact(package, package.releases[-1])


def run(argv, cwd, env):
    base = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": cwd, "LANG": "C.UTF-8", "CI": "1", "npm_config_audit": "false",
            "npm_config_fund": "false", "npm_config_update_notifier": "false", "npm_config_cache": f"{cwd}/.npm"}
    try:
        done = subprocess.run(argv, cwd=cwd, env=base | env, capture_output=True, text=True, timeout=60)
        return done.returncode, (done.stdout + done.stderr)[-1500:]
    except subprocess.TimeoutExpired:
        return 124, "timeout"


def installed(cwd):
    for root in (f"{cwd}/node_modules/{NAME}/package.json",):
        if os.path.exists(root):
            return json.load(open(root))["version"]
    for folder, dirs, _ in os.walk(cwd):
        for d in dirs:
            found = re.fullmatch(rf"{NAME}-(.+)\.dist-info", d)
            if found and ".cache" not in folder:
                return found[1]
    return ""


def npm_lock(spec, resolved):
    _, data = archive(NPM)
    return json.dumps({"name": "app", "version": "1.0.0", "lockfileVersion": 3, "requires": True, "packages": {
        "": {"name": "app", "version": "1.0.0", "dependencies": {NAME: spec}},
        f"node_modules/{NAME}": {"version": YOUNG, "resolved": resolved, "integrity": integrity(data), "license": "MIT"}}})


def node_project(cwd, spec):
    json.dump({"name": "app", "version": "1.0.0", "dependencies": {NAME: spec} if spec else {}}, open(f"{cwd}/package.json", "w"))


def npm(binary, registry, setting, case, cwd):
    # npm 12 refuses every archive address by default (`allow-remote`); allowed here, so the row is about the cooldown.
    env = {"npm_config_registry": registry, "npm_config_replace_registry_host": "always", "npm_config_allow_remote": "all"} | setting
    url = f"{registry}/{NAME}/-/{archive(NPM)[0]}"
    node_project(cwd, {RANGE: "^1.0.0", EXACT: YOUNG, LOCK: "^1.0.0", LOCK_LOOSE: "^1.0.0", URL: ""}[case])
    if case in (LOCK, LOCK_LOOSE):
        open(f"{cwd}/package-lock.json", "w").write(npm_lock("^1.0.0", url))
    return run([binary, "ci" if case == LOCK else "install", *([url] if case == URL else [])], cwd, env)


def pnpm(registry, minutes, case, cwd):
    def workspace(value):
        open(f"{cwd}/pnpm-workspace.yaml", "w").write(f"packages: ['.']\nminimumReleaseAge: {value}\n")
    env = {"npm_config_registry": registry, "pnpm_config_registry": registry, "XDG_DATA_HOME": f"{cwd}/data", "XDG_CACHE_HOME": f"{cwd}/cache",
           "XDG_STATE_HOME": f"{cwd}/state"}
    node_project(cwd, {RANGE: "^1.0.0", EXACT: YOUNG, LOCK: "^1.0.0", LOCK_LOOSE: "^1.0.0", URL: ""}[case])
    if case in (LOCK, LOCK_LOOSE):
        workspace(0)
        code, out = run([PNPM, "install", "--lockfile-only"], cwd, env)
        assert YOUNG in open(f"{cwd}/pnpm-lock.yaml").read(), out
    workspace(minutes)
    if case == URL:
        return run([PNPM, "add", "-w", f"{registry}/{NAME}/-/{archive(NPM)[0]}"], cwd, env)
    return run([PNPM, "install", "--frozen-lockfile" if case == LOCK else "--no-frozen-lockfile"], cwd, env)


def py_url(base):
    name, data = archive(PYPI)
    digest = hashlib.sha256(data).hexdigest()
    if base.endswith("/pypi"):  # P12's mirror has its own layout below a prefix
        return f"{base}/files/{NAME}/{name}", digest
    return f"{base}/packages/{digest[:2]}/{digest[2:4]}/{digest[4:]}/{name}", digest


def pip(binary, base, env, case, cwd):
    url, digest = py_url(base)
    open(f"{cwd}/lock.txt", "w").write(f"{NAME}=={YOUNG} --hash=sha256:{digest}\n")
    what = {RANGE: [f"{NAME}>=1.0"], EXACT: [f"{NAME}=={YOUNG}"], LOCK: ["--no-deps", "--require-hashes", "-r", "lock.txt"], URL: [url]}[case]
    return run([*binary, "install", "--disable-pip-version-check", "--no-cache-dir", "--index-url", f"{base}/simple/", "--target", f"{cwd}/out",
                *what], cwd, env)


def uv(base, newer, case, cwd, lock_from=""):
    url, _ = py_url(base)
    env = {"UV_INDEX_URL": f"{base}/simple/", "UV_CACHE_DIR": f"{cwd}/.cache", "UV_PYTHON": "/usr/bin/python3", "UV_NO_CONFIG": "1"}
    spec = {RANGE: f"{NAME}>=1.0", EXACT: f"{NAME}=={YOUNG}", LOCK: f"{NAME}>=1.0", LOCK_LOOSE: f"{NAME}>=1.0", URL: f"{NAME} @ {url}"}[case]
    open(f"{cwd}/pyproject.toml", "w").write(f'[project]\nname = "app"\nversion = "1.0.0"\nrequires-python = ">=3.11"\ndependencies = ["{spec}"]\n')
    if case in (LOCK, LOCK_LOOSE):
        made = lock_from or base  # a lock written elsewhere names another index: the mirror's addresses take its place
        code, out = run([UV, "lock"], cwd, env | {"UV_INDEX_URL": f"{made}/simple/"})
        text = open(f"{cwd}/uv.lock").read()
        assert YOUNG in text, out
        text = re.sub(re.escape(made) + r"/packages/[^/]+/[^/]+/[^/]+/", f"{base}/files/{NAME}/", text) if lock_from else text
        open(f"{cwd}/uv.lock", "w").write(text.replace(f"{made}/simple", f"{base}/simple"))
    return run([UV, "sync", *(["--frozen"] if case == LOCK else [])], cwd, env | ({"UV_EXCLUDE_NEWER": newer} if newer else {}))


def start_product(upstream, port, home, filtered=True):
    """The product on `home`'s storage; `filtered=False` is a mirror that ran before its filter was switched on."""
    rule = f"filters:\n  '@verdaccio/package-filter':\n    minAgeDays: {DAYS}\n" if filtered else ""
    open(f"{home}/config.yaml", "w").write(
        f"storage: {home}/storage\nauth: {{}}\nuplinks:\n  up:\n    url: {upstream}/\n    cache: true\npackages:\n  '**':\n    access: $all\n"
        f"    proxy: up\n{rule}log: {{type: file, path: {home}/log, level: warn}}\n")
    process = subprocess.Popen([PRODUCT, "-c", f"{home}/config.yaml", "-l", f"127.0.0.1:{port}"], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, env={"HOME": home, "PATH": "/usr/local/bin:/usr/bin:/bin"})
    base = f"http://127.0.0.1:{port}"
    for _ in range(120):
        try:
            seen = json.load(urllib.request.urlopen(f"{base}/{NAME}", timeout=5))
            return process, base, sorted(seen["versions"])
        except OSError:
            time.sleep(0.25)
    raise RuntimeError("the product did not start: " + open(f"{home}/log").read()[-500:])


def start_factory(root):
    """P12's own mirror on its real code, over the same synthetic registry. `root` is the factory's tree, mounted read-only."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    sys.path[:0] = [root, f"{root}/shared", f"{root}/prototypes/p12-package-path/src"]
    from adapters.registry.npm.adapter import NpmRegistry
    from adapters.registry.pypi.adapter import Platform, PypiRegistry
    from p12.catalogue import Catalogue
    from p12.mirror import Asker, Mirror
    from p12.rules import Rules
    from p12.upstream import Overlay
    forms = [NpmRegistry(), PypiRegistry(Platform(minor=sys.version_info.minor))]
    mirror = Mirror(forms, Overlay(Registry(PACKAGES)), Catalogue(), {NPM: {NAME}, PYPI: {NAME}}, rules=Rules(cooldown_days=DAYS))

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            _, ecosystem, path = self.path.split("/", 2)
            answer = mirror.get(ecosystem, path, Asker("bench"))
            self.send_response(answer.status)
            for key, value in {"Content-Type": answer.content_type, "Content-Length": str(len(answer.body)), **answer.headers}.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(answer.body)

        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}"


def main():
    server = serve(Registry(PACKAGES))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    direct = server.base
    process, product, visible = start_product(direct, PRODUCT_PORT, tempfile.mkdtemp())
    # The same product with the young archive already in its storage when the filter is switched on.
    home = tempfile.mkdtemp()
    earlier, cached, _ = start_product(direct, CACHED_PORT, home, filtered=False)
    urllib.request.urlopen(f"{cached}/{NAME}/-/{archive(NPM)[0]}", timeout=10).read()
    time.sleep(3)  # it writes the archive to its storage after it has answered
    earlier.terminate()
    earlier.wait()
    second, cached, _ = start_product(direct, CACHED_PORT, home)
    def status(url):
        try:
            return urllib.request.urlopen(url, timeout=10).status
        except urllib.error.HTTPError as exc:
            return exc.code
    stored = [f for f in subprocess.run(["find", home, "-type", "f"], capture_output=True, text=True).stdout.split()
              if f.endswith(archive(NPM)[0])]
    invented = "zz-invented-name-0001"
    probes = {"archive_in_storage_before_the_filter": bool(stored), "its_direct_address_now": status(f"{cached}/{NAME}/-/{archive(NPM)[0]}"),
              "invented_name_answer": status(f"{product}/{invented}")}
    probes["invented_name_reached_the_upstream"] = any(invented in path for path in server.seen)
    npm_cases, py_cases = (RANGE, EXACT, LOCK, LOCK_LOOSE, URL), (RANGE, EXACT, LOCK, URL)
    # As a variable, the way a cell would set it: a pip that is too old for the setting ignores it without a word.
    pip_week = {"PIP_UPLOADED_PRIOR_TO": f"P{DAYS}D"}
    week = {"npm_config_min_release_age": str(DAYS)}
    jobs = {
        ("npm 12.2.3", "client setting"): (npm_cases, lambda c, d: npm(NPM12, direct, week, c, d)),
        ("npm 12.2.3", "no setting (control)"): (npm_cases, lambda c, d: npm(NPM12, direct, {}, c, d)),
        ("npm 10.9.9 (cell and gate images)", "client setting"): (npm_cases, lambda c, d: npm(NPM10, direct, week, c, d)),
        ("pnpm 12.29.0", "client setting"): (npm_cases, lambda c, d: pnpm(direct, DAYS * 1440, c, d)),
        ("pnpm 12.29.0", "no setting (control)"): (npm_cases, lambda c, d: pnpm(direct, 0, c, d)),
        ("uv 0.13.15", "client setting"): (npm_cases, lambda c, d: uv(direct, f"{DAYS} days", c, d)),
        ("uv 0.13.15", "no setting (control)"): (npm_cases, lambda c, d: uv(direct, "", c, d)),
        ("pip 26.3.1", "client setting"): (py_cases, lambda c, d: pip(PIP26, direct, pip_week, c, d)),
        ("pip 26.3.1", "no setting (control)"): (py_cases, lambda c, d: pip(PIP26, direct, {}, c, d)),
        ("pip 23.0.1 (cell and gate images)", "client setting"): (py_cases, lambda c, d: pip(PIP23, direct, pip_week, c, d)),
        ("npm 12.2.3", "existing mirror product"): (npm_cases, lambda c, d: npm(NPM12, product, {}, c, d)),
        ("npm 10.9.9 (cell and gate images)", "existing mirror product"): (npm_cases, lambda c, d: npm(NPM10, product, {}, c, d)),
        ("pnpm 12.29.0", "existing mirror product"): (npm_cases, lambda c, d: pnpm(product, 0, c, d) if c not in (LOCK, LOCK_LOOSE) else pnpm_locked(product, c, d)),
    }

    if root := os.environ.get("P12_FACTORY"):
        own = start_factory(root)
        ours, theirs, label = f"{own}/npm", f"{own}/pypi", "P12's mirror, no client setting"
        jobs |= {
            ("npm 12.2.3", label): (npm_cases, lambda c, d: npm(NPM12, ours, {}, c, d)),
            ("npm 10.9.9 (cell and gate images)", label): (npm_cases, lambda c, d: npm(NPM10, ours, {}, c, d)),
            ("pnpm 12.29.0", label): (npm_cases, lambda c, d: pnpm(ours, 0, c, d) if c not in (LOCK, LOCK_LOOSE) else pnpm_locked(ours, c, d)),
            ("uv 0.13.15", label): (npm_cases, lambda c, d: uv(theirs, "", c, d, lock_from=direct)),
            ("pip 26.3.1", label): (py_cases, lambda c, d: pip(PIP26, theirs, {}, c, d)),
            ("pip 23.0.1 (cell and gate images)", label): (py_cases, lambda c, d: pip(PIP23, theirs, {}, c, d)),
        }

    jobs[("npm 12.2.3", "existing mirror product, archive cached before")] = (npm_cases, lambda c, d: npm(NPM12, cached, {}, c, d))

    def one(key, case, work):
        cwd = tempfile.mkdtemp()
        try:
            code, out = work(case, cwd)
            got = installed(cwd)
        except AssertionError as exc:
            code, out, got = -1, f"set-up failed: {exc}"[:1500], ""
        shutil.rmtree(cwd, ignore_errors=True)
        outcome = "YOUNG INSTALLED" if got == YOUNG else f"older version ({got})" if got else "refused"
        return {"client": key[0], "control": key[1], "asked": case, "outcome": outcome, "exit": code, "message": out[-700:] if not got else ""}

    def pnpm_locked(registry, case, cwd):
        # The lock is made against the unfiltered registry, as a lock written elsewhere would be.
        open(f"{cwd}/pnpm-workspace.yaml", "w").write("packages: ['.']\nminimumReleaseAge: 0\n")
        node_project(cwd, "^1.0.0")
        env = {"XDG_DATA_HOME": f"{cwd}/data", "XDG_CACHE_HOME": f"{cwd}/cache", "XDG_STATE_HOME": f"{cwd}/state"}
        code, out = run([PNPM, "install", "--lockfile-only"], cwd, env | {"pnpm_config_registry": direct, "npm_config_registry": direct})
        assert YOUNG in open(f"{cwd}/pnpm-lock.yaml").read(), out
        return run([PNPM, "install", "--frozen-lockfile" if case == LOCK else "--no-frozen-lockfile"], cwd,
                   env | {"pnpm_config_registry": registry, "npm_config_registry": registry})

    with cf.ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(lambda j: one(*j), [(k, c, w) for k, (cases, w) in jobs.items() for c in cases]))
    process.terminate()
    second.terminate()
    print("P12-BENCH " + json.dumps({"rows": rows, "product_visible_versions": visible, "product_probes": probes}))


if __name__ == "__main__":
    main()
