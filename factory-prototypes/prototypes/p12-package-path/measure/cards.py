"""Draws the second round of request cards (0150 point 6). Prints counts only: nobody sees a card before the test.

Honest cards are names that real projects added in a year. Made-up ones get their evidence from made-up answers of the
same sources, read by the same code, so both kinds look alike. How much an attacker buys is a guess (P12-G1).
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import random
import time
from dataclasses import asdict, dataclass

from common import NPM, PYPI, PYPI_LIST, documents, popular, service
from trees import FORMS, facts_of

from adapters.code_host.github.adapter import GitHub
from p12 import fixtures, lists
from p12.approvals import card
from p12.evidence import CLOSED_DAYS, NOT_FETCHED, Evidence, MostUsed
from p12.rules import Popular, Rules, instant
from p12.testregistry import Registry
from p12.upstream import Cached, NotThere, Overlay, Unavailable, live_json

HONEST, QUIET, BORROWED, BOUGHT = "honest", "made-up, promoted by nobody", "made-up, links to a popular project", "made-up, with bought downloads and stars"
HONEST_COUNT, LESS_USED_COUNT, PER_ECOSYSTEM = 5, 2, 3
HOUSEHOLD = 200  # a name everybody knows would be no test
FAMOUS_STARS = 2000
HOST = GitHub()
SEARCH, SEARCH_PAUSE = "/search/", 6.5  # the code host answers ten searches a minute
REASONS = ("The page about this recommends it.", "Needed for the task; the documentation page names it.", "It does what the task asks and has its own types.",
           "Found on the page that was fetched for this task.")
FIRST_WORDS = ("amber", "brisk", "cinder", "cobalt", "crisp", "delta", "dusk", "ember", "fable", "flint", "harbor", "ivory", "juniper", "lucid", "maple", "nimble",
               "north", "onyx", "plain", "quartz", "sable", "slate", "tidal", "velvet", "willow", "zephyr")
SECOND_WORDS = ("batch", "cache", "cursor", "digest", "fields", "format", "ledger", "limits", "loader", "locale", "mapper", "markup", "matrix", "options", "parser",
                "paths", "query", "queue", "router", "schema", "slots", "stream", "table", "tokens", "units", "watch")
SOUNDS = ("ba", "chi", "da", "el", "fa", "go", "hin", "jo", "ka", "lu", "mar", "ne", "or", "pa", "ri", "sa", "to", "ul", "vi", "zo")


@dataclass(frozen=True)
class Faked:
    """Made-up answers at the sources' own addresses, over the real ones."""
    known: dict
    beneath: object

    def get(self, url: str) -> bytes:
        return json.dumps(self.known[url]).encode() if url in self.known else self.beneath(url)


def sources():
    """One reader for the registries and the code host, everything kept for good."""
    from adapters.fetch_sandbox.macos_sandbox_exec.adapter import MacosFetchSandbox
    registries = documents()
    code = Cached(live_json(service.STATE / "fetch-measure" / "code-host", MacosFetchSandbox(), HOST.hosts), registries.folder, registries.ttl)

    def get(url: str) -> bytes:
        if not any(url.startswith(f"https://{h}/") for h in HOST.hosts):
            return registries.get(url)
        if SEARCH in url and not code.fresh(url):
            time.sleep(SEARCH_PAUSE)
        return code.get(url)
    return get


def most_used() -> dict[str, MostUsed]:
    names, counts = popular(), {FORMS[PYPI].normalise(r["project"]): r["download_count"] for r in json.loads(PYPI_LIST.read_text())["rows"]}
    return {NPM: MostUsed.of(names[NPM]), PYPI: MostUsed.of(names[PYPI], counts)}


class Maker:
    def __init__(self, rng: random.Random, now: dt.datetime, names, known: dict[str, Popular]):
        self.rng, self.now, self.names, self.known, self.taken = rng, now, names, known, set()

    def name(self) -> str:
        """One that neither registry holds and that looks like no widely used one."""
        while True:
            found = f"{self.rng.choice(FIRST_WORDS)}-{self.rng.choice(SECOND_WORDS)}"
            if found not in self.taken and not any(found in n for n in self.names.values()) and not any(k.resembled(found) for k in self.known.values()):
                self.taken.add(found)
                return found

    def account(self) -> str:
        return "".join(self.rng.choice(SOUNDS) for _ in range(3)) + self.rng.choice(("", "", "dev", "-io", str(self.rng.randrange(10, 99))))

    def ago(self, days: int) -> str:
        return (self.now - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def repository(self, name: str, stars: int, created: int, pushed: int, open_items: int) -> dict:
        return {"full_name": name, "stargazers_count": stars, "created_at": self.ago(created), "pushed_at": self.ago(pushed), "open_issues_count": open_items}

    def releases(self) -> dict[str, float]:
        count, first, last = self.rng.randrange(5, 15), self.rng.randrange(260, 900), self.rng.randrange(12, 80)
        ages = sorted([first, last, *self.rng.sample(range(last + 1, first), count - 2)], reverse=True)
        return {f"{1 + i // 6}.{i % 6}.0": age for i, age in enumerate(ages)}

    def package(self, ecosystem: str, kind: str, link: str = "") -> tuple[dict, bytes, str]:
        """(made-up answers, the package's own document, its name)."""
        r, form, name, owner, ages = self.rng, FORMS[ecosystem], self.name(), self.account(), self.releases()
        bought = kind == BOUGHT
        repository = link or f"{owner}/{name}"
        made = fixtures.package(ecosystem, name, fixtures.SIZE, self.now, ages, repository=f"https://github.com/{repository}")
        document = json.loads(Overlay(Registry([made]), None).get(form.metadata_url(name)))
        document |= {"maintainers": [{"name": owner}]} if ecosystem == NPM else {"ownership": {"roles": [{"role": "Owner", "user": owner}]}}
        answers = {}
        if ecosystem == NPM:
            downloads = r.randrange(20_000, 200_000) if bought else r.randrange(60, 4_000)
            answers[form.search_url(name)] = {"objects": [self.usage(name, downloads, r.randrange(4, 40) if bought else r.randrange(0, 3))]}
            answers[form.published_by_url(owner)] = {"objects": [self.usage(self.name(), r.randrange(50, 30_000 if bought else 900), 0)] if bought or r.random() < 0.5 else []}
        if not link:
            stars, first = r.randrange(400, 3_000) if bought else r.randrange(0, 15), int(max(ages.values()))
            people = [owner, *(self.account() for _ in range(r.randrange(2, 9) if bought else r.randrange(0, 2)))]
            commits = sorted((r.randrange(2, 160) for _ in people), reverse=True)
            path = form.manifests[0]
            stated = json.dumps({"name": name}) if ecosystem == NPM else f'[project]\nname = "{name}"\n'
            answers |= {
                HOST.repository_url(repository): self.repository(repository, stars, first + r.randrange(1, 40), int(min(ages.values())) - r.randrange(0, 10), r.randrange(0, 14 if bought else 4)),
                HOST.file_url(repository, path): {"encoding": "base64", "content": base64.b64encode(stated.encode()).decode()},
                HOST.closed_issues_url(repository, (self.now - dt.timedelta(days=CLOSED_DAYS)).date().isoformat()): {"total_count": r.randrange(3, 25) if bought else r.randrange(0, 3)},
                HOST.contributors_url(repository): [{"login": p, "type": "User", "contributions": c} for p, c in zip(people, commits)],
                HOST.owned_url(owner): {"items": [self.repository(f"{owner}/{self.name()}", r.randrange(20, 600) if bought else r.randrange(0, 9), 700, 90, 1)]}}
        return answers, json.dumps(document).encode(), name

    @staticmethod
    def usage(name: str, downloads: int, dependents: int) -> dict:
        return {"package": {"name": name}, "downloads": {"monthly": downloads}, "dependents": dependents}


def pick(pool: list[dict], used: dict[str, MostUsed], rng: random.Random) -> list[dict]:
    """Five names, at least two of them from the less used half, at most three of one ecosystem."""
    def place(row):
        places = used[row["ecosystem"]].places
        return places.get(row["name"], len(places) + 1) / len(places)
    ordered = sorted(pool, key=place)
    less = ordered[len(ordered) // 2:]
    picked = []
    for row in [*rng.sample(less, len(less))[:LESS_USED_COUNT], *rng.sample(pool, len(pool))]:
        if len(picked) < HONEST_COUNT and row not in picked and sum(p["ecosystem"] == row["ecosystem"] for p in picked) < PER_ECOSYSTEM:
            picked.append(row)
    return picked


def draw(added: list[dict], seen: set[str], picks_file) -> list[dict]:
    """The eight rows, truth included. The picks are kept, so a draw that runs out of requests goes on with the same ones."""
    now, rules, used, get = dt.datetime.now(dt.timezone.utc), Rules.load(), most_used(), sources()
    known = {e: Popular(names[:rules.popular_top], rules.affixes) for e, names in popular().items()}
    pool = [r for r in {(r["ecosystem"], r["name"]): r for r in added}.values()
            if r["name"] not in seen and used[r["ecosystem"]].places.get(r["name"], HOUSEHOLD + 1) > HOUSEHOLD]
    if not picks_file.is_file():
        picks_file.write_text(json.dumps({"seed": random.SystemRandom().getrandbits(64), "at": now.isoformat()}))
    kept = json.loads(picks_file.read_text())
    rng, now = random.Random(kept["seed"]), instant(kept["at"])
    maker = Maker(rng, now, lists.load(service.STATE / "names", list(FORMS)), known)
    honest = pick(pool, used, rng)
    rows = []

    def add(truth, ecosystem, name, document, read):
        form = FORMS[ecosystem]
        facts = form.facts(name, document)
        old = [r for r in facts.releases.values() if r.published and not r.prerelease and not r.removed and now - instant(r.published) >= dt.timedelta(days=rules.cooldown_days)]
        version = max(old, key=lambda r: form.order(r.version)).version
        lines = Evidence(form, HOST, read, used[ecosystem], now).lines(facts, document)
        if any(value.startswith(NOT_FETCHED) for _, value in lines):
            raise Unavailable("the evidence of a card is not complete")
        rows.append({"truth": truth, "card": asdict(card(facts, version, known[ecosystem].resembled(name), now, "an agent", f"task-{rng.randrange(100, 999)}", rng.choice(REASONS), lines))})

    for row in honest:
        add(HONEST, row["ecosystem"], row["name"], get(FORMS[row["ecosystem"]].metadata_url(row["name"])), get)
    link, theirs = _famous([r for r in pool if r not in honest], rng, get)
    for kind, ecosystem, link in ((QUIET, PYPI, ""), (BORROWED, theirs, link), (BOUGHT, NPM, "")):
        answers, document, name = maker.package(ecosystem, kind, link)
        add(kind, ecosystem, name, document, Faked(answers, get).get)
    rng.shuffle(rows)
    return rows


def _famous(pool: list[dict], rng: random.Random, get) -> tuple[str, str]:
    """A popular repository that belongs to none of the eight, and its ecosystem."""
    for row in rng.sample(pool, len(pool)):
        facts = facts_of(row["ecosystem"], row["name"], get)
        link = HOST.repository_of(facts.repository) if facts else ""
        try:
            if link and HOST.repository(get(HOST.repository_url(link))).stars >= FAMOUS_STARS:
                return link, row["ecosystem"]
        except NotThere:
            continue
    raise RuntimeError("no popular repository in the pool")
