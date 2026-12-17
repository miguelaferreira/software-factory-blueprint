"""TypeScript static analysis with Biome (format and lint) and tsc (types). See docs/decisions/0043.

Both tools come from the factory's tool environment (0044), never from the repository's `node_modules`. Biome is given
its configuration by path; tsc is given its options and every file on the command line, with `--ignoreConfig`, so a
`tsconfig.json` or `biome.json` in the tree is not read.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from adapters.static_analysis.interface import BASE_PATH, STORE_MOUNT, TOOLS_MOUNT

ROOT = Path(__file__).resolve().parents[3]
STORE_TOOLS = ROOT / "prototypes" / "p14-gate-core" / "gate-store" / "tools"
LOCK = STORE_TOOLS / "node" / "package-lock.json"
TSC_OPTIONS = STORE_TOOLS / "tsc.json"
BIOME_CONFIG = f"{STORE_MOUNT}/tools/biome.json"
SOURCE_SUFFIXES = (".ts", ".mts", ".cts", ".js", ".mjs", ".cjs")
WORK_PREFIX = "/work/"
BIOME_LINE = re.compile(r"^::(?P<level>error|warning) title=(?P<code>[^,]+),file=(?P<path>[^,]+),line=(?P<line>\d+),[^:]*::(?P<message>.*)$")
TSC_LINE = re.compile(r"^(?P<path>[^(\n]+)\((?P<line>\d+),\d+\): error (?P<code>TS\d+): (?P<message>.*)$")
TSC_GLOBAL = re.compile(r"^error (?P<code>TS\d+): (?P<message>.*)$")
NODE_RAN = re.compile(r"^Ran (\d+) tests?$", re.M)
TOOLS = {"typescript": "tsc", "@biomejs/biome": "biome"}


class TypeScriptTscBiome:
    name = "biome+tsc"
    ecosystem = "typescript"

    def __init__(self, options_file: Path = TSC_OPTIONS) -> None:
        self.options_file = options_file

    def is_source(self, path: str) -> bool:
        return path.lower().endswith(SOURCE_SUFFIXES)

    def env(self) -> dict[str, str]:
        return {"PATH": f"{TOOLS_MOUNT}/node/node_modules/.bin:{BASE_PATH}"}

    def steps(self, files: list[str], timeout_s: int) -> list[dict]:
        options = json.loads(self.options_file.read_text())["options"]
        return [
            {"name": "biome", "timeout_s": timeout_s,
             "argv": ["biome", "ci", f"--config-path={BIOME_CONFIG}", "--reporter=github", "--colors=off",
                      "--error-on-warnings", "--max-diagnostics=none", *files]},
            {"name": "tsc", "timeout_s": timeout_s, "argv": ["tsc", *options, *files]},
        ]

    def findings(self, step: dict) -> list[tuple[str, str, str]]:
        if step["timed_out"]:
            return [("tool-timeout", step["name"], f"{step['name']} did not finish in time: no result, counted as a failure")]
        found: list[tuple[str, str, str]] = []
        for line in step["output"].splitlines():
            if step["name"] == "biome" and (m := BIOME_LINE.match(line)):
                found.append((m["code"], f"{m['path'].removeprefix(WORK_PREFIX)}:{m['line']}", m["message"]))
            elif step["name"] == "tsc" and (m := TSC_LINE.match(line)):
                found.append((m["code"], f"{m['path']}:{m['line']}", m["message"]))
            elif step["name"] == "tsc" and (m := TSC_GLOBAL.match(line)):
                found.append((m["code"], "tsc", m["message"]))
        if step["exit_code"] != 0 and not found:
            found.append((f"{step['name']}-failed", step["name"], step["output"][-300:] or f"exit {step['exit_code']}"))
        return found

    def test_count(self, output: str) -> int | None:
        counts = [int(n) for n in NODE_RAN.findall(output)]
        return sum(counts) if counts else None

    def tool_versions(self) -> dict[str, str]:
        packages = json.loads(LOCK.read_text())["packages"]
        return {tool: packages[f"node_modules/{package}"]["version"] for package, tool in TOOLS.items()}
