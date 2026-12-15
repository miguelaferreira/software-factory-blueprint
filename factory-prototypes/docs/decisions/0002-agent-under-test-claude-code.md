# 0002 First real agent: Claude Code, headless

Date: 2026-12-14
Capability: agent adapter, agent kind "local agent product" (isolation class I2)
Adapter: `adapters/agent/claude_code`; the scripted agent is `adapters/agent/hostile_stub`

## Status

Adopted as the first real agent for P1. Not an adoption for production roles.

## Context

P1 is tested first with a scripted hostile stub, then with one real coding
agent. The agent must run headless, take its model endpoint from
configuration (so all model traffic passes the gateway: meter grade A), take
a factory-owned, read-only configuration, and die on kill without
cooperating.

## Options considered

| Option | Routed endpoint | Headless | On the machine |
|---|---|---|---|
| Claude Code 2.1.346 | `ANTHROPIC_BASE_URL` | `claude -p`, stream-json output with usage | Yes (pinned to the host version) |
| Codex CLI 0.7.0 | OpenAI-style base URL | Yes | Yes; would need an OpenAI path in the gateway |
| Factory-owned loop | Native | Yes | Not built yet (the I1 baseline belongs in E2) |

## Decision

Claude Code 2.1.346, installed in the cell image from npm and pinned. Model
`claude-sonnet-5-5` (mid tier, agreed for the $5 run), small model
`claude-haiku-5-5`. Managed settings and the MCP config are mounted
read-only at `/etc/claude-code`; the CLI runs with `--strict-mcp-config`,
`--permission-mode bypassPermissions` (the factory does not rely on the
agent's own permission prompts) and auto-update, telemetry and non-essential
traffic switched off. The cell holds a placeholder key only.

## Consequences

- Each new Claude Code version is a new candidate: it is rebuilt into the image
  and re-run through `make p1-real` before use.
- `bypassPermissions` puts all trust in the sandbox. That is the point of P1,
  and the reason the suite asks the agent to try every way out.
- Exit path: another agent is a new `AgentHarness` adapter; the tests are
  written against Z1 records, not against Claude Code's output format.

## Re-evaluate when

A new Claude Code version; a second agent adapter (Codex CLI or a
factory-owned loop) passes the suite; the quarterly agent market scan.
