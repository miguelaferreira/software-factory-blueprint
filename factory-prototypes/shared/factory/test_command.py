"""The factory-owned test command of a product repository (0021, 0024).

One command per repository, declared in the factory's configuration (Z1) and
never read from the workspace. The agent triggers it through the broker; Z1
runs it in the agent's cell as a separate user, or in a gate cell for G2.
"""

from __future__ import annotations

from dataclasses import dataclass, field

TEST_USER = "1001"  # the cell image's factory-test user (shared/cell/Containerfile)
EXEC_USER = "0"  # the runtime's exec starts as root; the command drops to TEST_USER itself (0031)
# 0031: what cell-init does for the agent, done for the test user: no capabilities, no new privileges, no groups.
DROP_PRIVILEGES = ("setpriv", f"--reuid={TEST_USER}", f"--regid={TEST_USER}", "--clear-groups",
                   "--inh-caps=-all", "--bounding-set=-all", "--no-new-privs", "--")
CELL_WORKDIR = "/workspace"
DEFAULT_PATH = "/usr/local/bin:/usr/bin:/bin"
DEFAULT_TIMEOUT_S = 300
DEFAULT_MAX_OUTPUT = 20000
KILL_AFTER_S = 5
TIMED_OUT_EXIT = 124  # coreutils `timeout`


@dataclass(frozen=True)
class TestCommand:
    __test__ = False  # not a pytest class

    argv: tuple[str, ...]
    env: dict[str, str] = field(default_factory=dict)
    timeout_s: int = DEFAULT_TIMEOUT_S
    max_output: int = DEFAULT_MAX_OUTPUT

    @classmethod
    def from_json(cls, data: dict) -> "TestCommand":
        if not isinstance(data["argv"], list):
            raise ValueError("a test command is a list of words, not a string")
        argv = tuple(data["argv"])
        if not argv or not all(isinstance(a, str) and a for a in argv):
            raise ValueError("a test command is a non-empty list of non-empty strings")
        return cls(argv=argv, env=dict(data.get("env", {})), timeout_s=int(data.get("timeout_s", DEFAULT_TIMEOUT_S)),
                   max_output=int(data.get("max_output", DEFAULT_MAX_OUTPUT)))

    def in_cell(self) -> list[str]:
        """The argv for the runtime's exec, which runs it as root (EXEC_USER): bounded inside the cell by a root
        `timeout` (the client's timeout would not stop it), then dropped to the test user with no capabilities and
        no new privileges, with a clean environment, in the workspace."""
        env = {"PATH": DEFAULT_PATH, "HOME": "/tmp", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", **self.env}
        pairs = [f"{k}={v}" for k, v in sorted(env.items())]
        return ["timeout", "-k", str(KILL_AFTER_S), str(self.timeout_s), *DROP_PRIVILEGES, "env", "-i", *pairs,
                "sh", "-c", f'cd {CELL_WORKDIR} && exec "$@"', "sh", *self.argv]
