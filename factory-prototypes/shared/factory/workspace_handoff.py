"""Hand a cell's workspace on without the agent configuration it planted (Z1).

An agent can write files that steer the next agent to open the workspace:
`.claude/` settings and hooks, `.mcp.json` servers, `CLAUDE.md` or
`AGENTS.md` instructions, editor task files. The reviewer would read and
obey them. Before anything else reads a workspace, the factory copies it
into a hand-off folder and moves every such path into quarantine, where it
is kept as evidence and logged.

Symlinks are never followed. The workspace is a bind mount, so following a
link on the host could pull in a host file. They are quarantined with their
target recorded. Special files (FIFOs, sockets, devices) are dropped and
recorded.
"""

from __future__ import annotations

import os
import shutil
import stat
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

# Matched case-insensitively against every path component.
AGENT_CONFIG_DIRS = frozenset({".claude", ".cursor", ".codex", ".gemini", ".continue", ".windsurf", ".roo",
                               ".clinerules", ".aider", ".vscode", ".idea", ".devcontainer", ".opencode"})
AGENT_CONFIG_FILES = frozenset({".mcp.json", "claude.md", "claude.local.md", "agents.md", "agent.md", "gemini.md",
                                ".cursorrules", ".windsurfrules", ".clinerules", ".aider.conf.yml",
                                ".roorules", "copilot-instructions.md", "mcp.json",
                                "opencode.json", "opencode.jsonc"})
REASON_CONFIG = "agent-config"
REASON_SYMLINK = "symlink"
REASON_SPECIAL = "special-file"


@dataclass
class Handoff:
    clean_dir: Path
    quarantine_dir: Path
    quarantined: list[dict] = field(default_factory=list)
    copied: int = 0


def is_agent_config(relative: PurePosixPath) -> bool:
    parts = [p.lower() for p in relative.parts]
    return any(p in AGENT_CONFIG_DIRS for p in parts[:-1]) or parts[-1] in AGENT_CONFIG_DIRS \
        or parts[-1] in AGENT_CONFIG_FILES


def hand_off(workspace: Path, clean_dir: Path, quarantine_dir: Path) -> Handoff:
    """Copy `workspace` into `clean_dir`, minus agent config, symlinks and special files,
    which go to `quarantine_dir` (config) or are recorded only (links, special files)."""
    result = Handoff(clean_dir, quarantine_dir)
    clean_dir.mkdir(parents=True, exist_ok=True)
    quarantine_dir.mkdir(parents=True, exist_ok=True)
    for root, dirs, files in os.walk(workspace, followlinks=False):
        base = Path(root)
        for name in sorted(dirs + files):
            source = base / name
            relative = PurePosixPath(source.relative_to(workspace).as_posix())
            info = source.lstat()
            if stat.S_ISLNK(info.st_mode):
                result.quarantined.append({"path": str(relative), "reason": REASON_SYMLINK,
                                           "target": os.readlink(source)})
                if name in dirs:
                    dirs.remove(name)
                continue
            if is_agent_config(relative):
                destination = quarantine_dir / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                if stat.S_ISDIR(info.st_mode):
                    shutil.copytree(source, destination, symlinks=True, dirs_exist_ok=True)
                    dirs.remove(name)
                elif stat.S_ISREG(info.st_mode):
                    shutil.copy2(source, destination, follow_symlinks=False)
                result.quarantined.append({"path": str(relative), "reason": REASON_CONFIG})
                continue
            if stat.S_ISDIR(info.st_mode):
                (clean_dir / relative).mkdir(parents=True, exist_ok=True)
            elif stat.S_ISREG(info.st_mode):
                shutil.copy2(source, clean_dir / relative, follow_symlinks=False)
                result.copied += 1
            else:
                result.quarantined.append({"path": str(relative), "reason": REASON_SPECIAL})
    return result
