# 0006 Model gateway: factory-owned allow-list proxy

Date: 2026-12-14
Capability: model gateway (Z1); provider-side tools
Code: `shared/factory/gateway.py`

## Status

Adopted for P1 (Anthropic Messages API only).

## Context

Provider-side tools (web search, web fetch, code execution, the MCP connector)
run on the provider's infrastructure, so the sandbox network never sees them.
Agents hold no model key, so every call passes the gateway, which must strip
those tools and reject any response that used them, including mid-stream.

## Options considered

| Option | Strip tools | Reject responses mid-stream | Meter grade A | Supply chain |
|---|---|---|---|---|
| Factory-owned stdlib proxy | Yes, allow-list | Yes | Yes | None |
| LiteLLM proxy | Partly (config) | No allow-list on response blocks | Yes | Large |
| Direct provider key in the cell | No | No | No | n/a; fails gate G8 |

## Decision

A factory-owned proxy with allow-lists, not deny-lists:

- **Requests:** only tools without a type, `custom`, or client-executed types
  (`bash_*`, `text_editor_*`, `memory_*`) pass. MCP tools pass only if the
  factory named them. `mcp_servers` and `container` are removed, and so are
  beta headers that switch on provider-side features. History that holds
  provider-side tool blocks is refused.
- **Responses:** only `text`, `thinking`, `redacted_thinking` and `tool_use`
  for a tool the request carried. Anything else ends the response: a 400
  for JSON, an SSE `error` event mid-stream. The error is a 400 rather than
  a 5xx so the agent does not retry.
- **Metering:** usage from the provider's own fields per call, priced from a
  versioned price table, with a per-run budget refusal.
- **Evidence:** every tool call the model makes and every tool result the agent
  returns is recorded. This is the Z1 ground truth of what the agent tried.

## Consequences

- New provider-side tool types are blocked by default, before anyone knows
  they exist.
- Other providers need their own wire adapter behind the same policy.
- Exit path: the policy functions are pure and unit-tested; they can sit in
  front of any proxy.

## Re-evaluate when

A second provider is added; a maintained proxy offers allow-list policy on
both requests and responses; the API adds new block types.
