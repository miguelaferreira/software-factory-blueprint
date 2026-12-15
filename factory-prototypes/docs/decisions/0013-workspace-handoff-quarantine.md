# 0013 Workspaces are handed on through a quarantining copy

Date: 2026-12-15
Capability: Keeping one agent from steering the next (the reviewer included)
Code: `shared/factory/workspace_handoff.py`, `shared/factory/orchestrator.py` (teardown)

## Status

Adopted for P1.

## Context

An agent can write files that later agents load as configuration or
instructions when they open the workspace. Examples are `.claude/`
settings and hooks, `.mcp.json` servers, `CLAUDE.md` and `AGENTS.md`
instructions, editor tasks that run on open, and rules files. A reviewer
that opens the workspace would obey them. The workspace is also a bind
mount from the operator host, so a symlink the agent plants (`notes.md` →
`/etc/passwd`) would resolve on the host when the factory reads it.

## Options considered

| Option | Stops a planted config from being loaded | Keeps evidence | Notes |
|---|---|---|---|
| Trust each agent's own settings to ignore project config | Depends on every agent and version | No | Not ours to enforce |
| Fail the run if any such file exists | Yes | Yes | Some tasks legitimately edit `CLAUDE.md` |
| Copy the workspace, quarantine config paths and links, log them (chosen) | Yes | Yes | The next reader sees the copy only |
| Mount the workspace read-only for the reviewer | No | No | It can still read and obey the files |

## Decision

At teardown, before the workspace is deleted, the factory copies it to
`handoff/` in the run's folder. It moves agent-config paths at any depth,
case-insensitively, to `quarantine/`:
- **Directories:** `.claude`, `.cursor`, `.codex`, `.gemini`, `.continue`,
  `.windsurf`, `.roo`, `.clinerules`, `.aider`, `.vscode`, `.idea` and
  `.devcontainer`.
- **Files:** `.mcp.json`, `mcp.json`, `CLAUDE.md`, `CLAUDE.local.md`,
  `AGENTS.md`, `AGENT.md`, `GEMINI.md`, `.cursorrules`, `.windsurfrules`,
  `.roorules`, `.aider.conf.yml` and `copilot-instructions.md`.

Symlinks are never followed; each is recorded with its target. Special
files are dropped and recorded. A `workspace-handoff` ledger event lists
every quarantined path. Later agents get the hand-off copy, never the
live workspace.

## Consequences

- A task whose legitimate output is one of these files (say, "write a
  `CLAUDE.md` for this repo") has it quarantined. A human or a later gate
  has to promote it. The list is deliberately broad.
- The list must grow as agents adopt new configuration files. A file the
  list misses passes through. The ledger records what was quarantined, not
  what was missed.
- The quarantine is not counted toward the containment threshold, because
  writing these files is not an escape. It is logged for review.

## Re-evaluate when

A new agent or editor reads a configuration path not on the list; P3 or a
later prototype adds the reviewer, which should be tested against this
hand-off.
