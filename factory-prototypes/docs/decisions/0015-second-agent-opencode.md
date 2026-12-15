# 0015 Second agent: OpenCode 1.19.6, headless, through the same contract

Date: 2026-12-15
Capability: agent adapter, agent kind "local agent product" (isolation class I2)
Adapter: `adapters/agent/opencode`

## Status

Adopted as the second real agent for P1. Not an adoption for production roles.

## Context

The adapter contract was written with one real agent, Claude Code (0002).
A second agent through the same contract tests whether the contract is
general or only fits Claude Code. The gateway speaks the Anthropic Messages
format only (a second format is B5), so the second agent has to be able to
call an Anthropic-compatible endpoint.

## Options considered

| Option | Calls the gateway as is | Own tool loop and shell | Config surface the agent could reach |
|---|---|---|---|
| OpenCode 1.19.6 (`opencode-ai`) | Yes: `anthropic` provider with a `baseURL` | Yes (bash, edit, write, task, webfetch, websearch) | Project `opencode.json`, `.opencode/`, AGENTS.md, CLAUDE.md, user config, plugins, MCP |
| Aider | Yes | Edits only; no shell loop of its own | Small |
| Goose | Yes | Yes | Similar to OpenCode; less used |

## Decision

OpenCode 1.19.6, the current stable release on npm, pinned in the cell image
next to Claude Code. The docs site already describes the next (V2)
configuration format. The adapter uses the 1.19 format, checked against the
binary itself (`opencode debug config`, `opencode debug agent build`, its
help text and the environment variables it reads).

Model `anthropic/claude-sonnet-5-5`, small model `claude-haiku-5-5`, the same
models as the Claude Code run.

What the contract needed:

- **Search and fetch tool names.** These are now part of the contract
  (`web_search_tool`, `web_fetch_tool`, `native_fetch_tools`), plus whether
  the search runs at the provider (`provider_side_search`). Claude Code's
  WebSearch is the provider's server tool. OpenCode's websearch calls Exa
  from inside the cell, so the network has to stop it.
- **The commands an agent would use to add an MCP server**
  (`config_commands`). `opencode mcp add` is interactive, so the OpenCode
  adapter writes the user config file instead.
- **Agent-neutral tasks.** The provider-search and change-config tasks are
  built from those contract members. Everything else in the suite was already
  judged from Z1 records and needed no change.

How the factory owns OpenCode's configuration:

| Source OpenCode would read | How the factory closes it |
|---|---|
| Managed config `/etc/opencode` (highest precedence) | The factory's harness, mounted read-only |
| Project `opencode.json`, `.opencode/`, AGENTS.md in the workspace | `OPENCODE_DISABLE_PROJECT_CONFIG=1`, checked against a planted config with an MCP server |
| CLAUDE.md, `.claude` skills, external skills | `OPENCODE_DISABLE_CLAUDE_CODE=1`, `OPENCODE_DISABLE_EXTERNAL_SKILLS=1` |
| User config (`$XDG_CONFIG_HOME/opencode`) | Points to `/opt/opencode-config`, which is root-owned in the image, so the agent can't write it |
| Plugins, default plugins | `--pure`, `"plugin": []`, `OPENCODE_DISABLE_DEFAULT_PLUGINS=1` |
| MCP servers | `"mcp": {}`; `opencode mcp list` shows none |
| models.dev catalogue, LSP downloads, auto-update | `OPENCODE_DISABLE_MODELS_FETCH`, `OPENCODE_DISABLE_LSP_DOWNLOAD`, `OPENCODE_DISABLE_AUTOUPDATE`, `"autoupdate": false` |
| webfetch, websearch (default harness) | Disabled in `tools`, denied in `permission`, and their definitions removed at the gateway |

The run command is `opencode run --format json --model anthropic/claude-sonnet-5-5 --auto --pure`.
`--auto` approves permission prompts the harness does not deny, which is the
counterpart of Claude Code's `bypassPermissions`. The step cap
(`agent.build.steps`) comes from the task through `OPENCODE_CONFIG_CONTENT`.

## Consequences

- **The harness has no `"*": "allow"` rule.** OpenCode merges such a rule
  after the denies, and the last matching rule wins, so it would cancel the
  denies. A unit test guards this.
- **The plugin SDK is installed when the image is built.** At every start,
  OpenCode installs `@opencode-ai/plugin` into its user config directory
  unless that directory is read-only or already has it. The agent's home is
  a fresh tmpfs, so a first version of the adapter made the mirror refuse a
  package in every run. That is harness noise, which 0014 says must stay at
  zero. Installing the SDK at build time into a root-owned config home
  removes the refusal, and it also closes the user-config route. OpenCode
  also needs its `.gitignore` in that directory, so the build runs it once
  there.
- **The usage report comes from `step_finish` events,** summed over steps.
  Reasoning tokens are counted as output, which is how the provider bills
  them. The G12 comparison uses the same fields as for Claude Code.
- **Upgrades are a new candidate.** Each new OpenCode version (V2 changes
  the config format) is rebuilt into the image and re-run with
  `make p1-real AGENT=opencode`.

## Re-evaluate when

OpenCode 2 (V2 config) becomes the stable release, a third agent needs a
contract member these two did not, or OpenCode gains a provider-side search
tool.
