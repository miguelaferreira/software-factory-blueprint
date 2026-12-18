"""One repository's protected tests in a gate cell: the mounts and variables every test job of G2 and G3 shares."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from adapters.environment.codes import PATH_PREFIX_KEY
from adapters.environment.interface import ENV_MOUNT
from adapters.sandbox.interface import Mount, SandboxRuntime
from p14 import gatecell
from p14.policy import Policy
from p15 import collect
from p15.ecosystems import Ecosystem

TEST_PATH = "/usr/local/bin:/usr/bin:/bin"


@dataclass
class Suite:
    runtime: SandboxRuntime
    image: str
    eco: Ecosystem
    policy: Policy
    mounts: list[Mount] = field(default_factory=list)  # the repository's environment, read-only (0044)

    @property
    def env(self) -> dict[str, str]:
        found = dict(self.eco.builder.test_env(ENV_MOUNT))
        prefix = found.pop(PATH_PREFIX_KEY, "")
        # 0056: the environment's executables after the system's, so none of them can stand in for an interpreter
        return found | {"PATH": f"{TEST_PATH}:{prefix}" if prefix else TEST_PATH}

    def tests_of(self, files: dict[str, str]) -> dict[str, str]:
        return {path: text for path, text in files.items() if self.eco.runner.is_test_file(path)}

    def plan(self, tests: dict[str, str], *, shadow: bool = True, coverage: bool = False, timeout_s: float | None = None,
             targets: dict[str, set[str]] | None = None, optional: dict[str, set[str]] | None = None,
             prefer: tuple[str, ...] = ()) -> collect.Plan:
        rules = self.policy.data["g2"]
        return collect.make_plan(self.eco.runner, tests, timeout_s=timeout_s or rules["file_timeout_s"], env=self.env,
                                 shadow_files=rules["shadow_files"] if shadow else 0, coverage=coverage,
                                 targets=targets if shadow else None, optional=optional if shadow else None, prefer=prefer)

    def run(self, job: dict, work: Path, gate: str, timeout_s: float) -> gatecell.CellRun:
        cell = self.policy.data["gate_cell"]
        return gatecell.run_job(self.runtime, self.image, job, mounts=[gatecell.tree_mount(work), *self.mounts],
                                timeout_s=timeout_s + cell["start_timeout_s"], gate=gate, tmpfs=gatecell.TEST_TMPFS,
                                cpus=cell["cpus"], memory=cell["memory"], nested_namespaces=True)

    def collect(self, tests: dict[str, str], work: Path, gate: str, *, shadow: bool = True, coverage: bool = False,
                targets: dict[str, set[str]] | None = None, optional: dict[str, set[str]] | None = None,
                prefer: tuple[str, ...] = ()) -> tuple[collect.Collected, gatecell.CellRun]:
        plan = self.plan(tests, shadow=shadow, coverage=coverage, targets=targets, optional=optional, prefer=prefer)
        run = self.run(plan.job(), work, gate, plan.runs[0]["timeout_s"] * max(1, len(plan.runs)) if plan.runs else 60)
        done = collect.judge(plan, run.runs)
        if run.error:
            done.incomplete.append(("gate-cell-failed", run.error))
        return done, run
