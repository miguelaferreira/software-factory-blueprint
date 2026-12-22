"""What the agent's cell gets so that it can check its own work: the gates' tools, their settings, and one script (0167).

All read-only, none of it secret, and none of it a verdict: the gates run again outside, on the files Z1 took.
"""

from __future__ import annotations

import shlex
from pathlib import Path

from adapters.environment.interface import ENV_MOUNT, TOOLS_MOUNT
from adapters.sandbox.interface import Mount
from adapters.static_analysis.interface import STORE_MOUNT
from p14 import gatecell
from p15 import envs
from p2 import repos
from p2.bench import Bench
from p15.ecosystems import ECOSYSTEMS, Ecosystem

FILES = "@@FILES@@"
CHECKS_MOUNT = "/factory/checks"
SCRIPT = "check"
STEP_TIMEOUT_S = 120


def script(eco: Ecosystem) -> str:
    """The steps of G1 for this language, on the files named on the command line."""
    env = " ".join(f"{k}={shlex.quote(v)}" for k, v in sorted(eco.analyzer.env().items()))
    lines = ["#!/bin/sh", f"# Usage: {CHECKS_MOUNT}/{SCRIPT} FILE...   Runs the gates' own tools on the files.",
             '[ $# -gt 0 ] || { echo "name at least one file" >&2; exit 2; }', "status=0"]
    for step in eco.analyzer.steps([FILES], STEP_TIMEOUT_S):
        argv = " ".join('"$@"' if word == FILES else shlex.quote(word) for word in step["argv"])
        lines += [f"echo '== {step['name']}'", f"env {env} timeout {STEP_TIMEOUT_S} {argv} || status=1"]
    return "\n".join([*lines, "exit $status", ""])


def mounts(bench: Bench, repository: str) -> tuple[list[Mount], list[Mount]]:
    """(for the factory's test command and the agent: the repository's environment and the harness; for the agent: the
    tools, the tools' settings and the script)."""
    eco = ECOSYSTEMS[bench.store.ecosystem(repository)]
    entry = bench.store.repository(repository)
    text = repos.repository(repository).text()
    own = bench.environments.resolve(repository, eco.builder, text[entry["lock"]], text.get(entry.get("manifest", ""), ""))
    lock, manifest, _allowed = bench.store.tools(eco.name)
    tools = bench.environments.resolve(eco.tools_name, eco.builder, lock, manifest)
    folder = repos.STATE / "checks" / eco.name
    folder.mkdir(parents=True, exist_ok=True)
    path: Path = folder / SCRIPT
    path.write_text(script(eco))
    path.chmod(0o755)
    return ([*envs.mounts(own, eco.builder, ENV_MOUNT), Mount(str(gatecell.HARNESS_DIR), gatecell.HARNESS_TARGET, read_only=True)],
            [Mount(str(tools.root), TOOLS_MOUNT, read_only=True), Mount(str(bench.store.root / "tools"), f"{STORE_MOUNT}/tools", read_only=True),
             Mount(str(folder), CHECKS_MOUNT, read_only=True)])
