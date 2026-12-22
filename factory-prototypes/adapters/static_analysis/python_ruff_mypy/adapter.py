"""Python static analysis with ruff (format and lint) and mypy (types). See docs/decisions/0026."""

from __future__ import annotations

import re
from pathlib import Path

from adapters.environment.interface import ENV_MOUNT
from adapters.static_analysis.interface import BASE_PATH, STORE_MOUNT, TOOLS_MOUNT
from adapters.interpreters import PYTHON

ROOT = Path(__file__).resolve().parents[3]
LOCK = ROOT / "prototypes" / "p14-gate-core" / "gate-store" / "tools" / "python" / "requirements.lock"  # the tool environment's lock (0044)
RUFF_CONFIG = f"{STORE_MOUNT}/tools/ruff.toml"
MYPY_CONFIG = f"{STORE_MOUNT}/tools/mypy.ini"
SOURCE_SUFFIXES = (".py", ".pyi")
REPOSITORY_PACKAGES = f"{ENV_MOUNT}/python"
RUFF_LINE = re.compile(r"^(?P<path>[^:\n]+):(?P<line>\d+):(?:\d+:)? (?P<code>[A-Z]+\d+) (?P<message>.*)$")
MYPY_LINE = re.compile(r"^(?P<path>[^:\n]+):(?P<line>\d+): (?P<level>error|note): (?P<message>.*?)(?:\s+\[(?P<code>[\w-]+)\])?$")
UNITTEST_RAN = re.compile(r"^Ran (\d+) tests? in ", re.M)
PYTEST_RAN = re.compile(r"(\d+) passed|(\d+) failed", re.M)


class PythonRuffMypy:
    name = "ruff+mypy"
    ecosystem = "python"

    def is_source(self, path: str) -> bool:
        return path.lower().endswith(SOURCE_SUFFIXES)

    def steps(self, files: list[str], timeout_s: int) -> list[dict]:
        ruff = ["ruff"]
        return [
            {"name": "ruff-format", "timeout_s": timeout_s,
             "argv": [*ruff, "format", "--check", "--config", RUFF_CONFIG, "--no-cache", *files]},
            {"name": "ruff-check", "timeout_s": timeout_s,
             "argv": [*ruff, "check", "--config", RUFF_CONFIG, "--no-cache", "--output-format", "concise",
                      *files]},
            {"name": "mypy", "timeout_s": timeout_s,
             "argv": [PYTHON, "-m", "mypy", "--config-file", MYPY_CONFIG, "--follow-imports=silent", "--no-incremental", "--show-error-codes", "--no-pretty",
                      "--no-color-output", "--no-error-summary", *files]},
        ]

    def env(self) -> dict[str, str]:
        """The repository's packages are on mypy's path and never on the interpreter's: a package that ships a
        `sitecustomize.py` would run inside the gate's tool process. `silent` hides what mypy says about files that
        aren't on the command line, which are the packages' only, because G1 names every source file of the repository."""
        return {"PATH": f"{TOOLS_MOUNT}/python/bin:{BASE_PATH}", "PYTHONPATH": f"{TOOLS_MOUNT}/python", "MYPYPATH": REPOSITORY_PACKAGES}

    def findings(self, step: dict) -> list[tuple[str, str, str]]:
        if step["timed_out"]:
            return [("tool-timeout", step["name"], f"{step['name']} did not finish in time: no result, counted as a failure")]
        found: list[tuple[str, str, str]] = []
        for line in step["output"].splitlines():
            if step["name"] == "ruff-format" and line.startswith("Would reformat: "):
                found.append(("format", line.split(": ", 1)[1], "not formatted as the gate store's configuration wants"))
            elif step["name"] == "ruff-check" and (m := RUFF_LINE.match(line)):
                found.append((m["code"], f"{m['path']}:{m['line']}", m["message"]))
            elif step["name"] == "mypy" and (m := MYPY_LINE.match(line)) and m["level"] == "error":
                found.append((m["code"] or "mypy", f"{m['path']}:{m['line']}", m["message"]))
        if step["exit_code"] != 0 and not found:
            found.append((f"{step['name']}-failed", step["name"], step["output"][-300:] or f"exit {step['exit_code']}"))
        return found

    def test_count(self, output: str) -> int | None:
        if m := UNITTEST_RAN.search(output):
            return int(m.group(1))
        counts = [int(a or b) for a, b in PYTEST_RAN.findall(output)]
        return sum(counts) if counts else None

    def tool_versions(self) -> dict[str, str]:
        pins = re.findall(r"^(ruff|mypy)==([\w.]+)", LOCK.read_text(), re.M)
        return dict(pins)
