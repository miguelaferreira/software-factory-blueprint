# 0016 Gateway portability: one policy, a wire adapter per provider format

Date: 2026-12-15
Capability: model gateway (Z1); provider-side tools
Code: `shared/factory/gateway.py` (Anthropic Messages only, today)

## Status

Proposed design. Not built in P1. This record answers Part B step 5 with a
design rather than code. Nothing here is measured.

## Context

The gateway (0006) speaks the Anthropic Messages API only. The factory must
not depend on one model provider, so the gateway needs to take a second
API format without weakening what it guarantees:

1. Provider-side tools never reach the provider, and a response that used
   one never reaches the agent.
2. Usage is metered from the provider's own figures, within a per-run budget.
3. Every tool call and tool result is recorded in the ledger.

The second format is OpenAI's: it is the most widely used one besides
Anthropic's, and many other providers and local model servers offer an
"OpenAI-compatible" endpoint. OpenAI has two formats:

- **Chat Completions** (`POST /v1/chat/completions`), the format the
  compatible servers copy.
- **Responses** (`POST /v1/responses`), where OpenAI's own server-side tools
  live.

The facts below about both were checked against OpenAI's API reference on
2026-12-15 (developers.openai.com: Responses create, streaming events, tools
guide, Chat Completions). Points the check could not confirm are marked
"to verify". A build starts by verifying them against the live API.

## Options considered

| Option | Keeps the allow-list policy | Effort | Supply chain |
|---|---|---|---|
| Wire adapter per format behind the existing policy | Yes, one per format | Two adapters, about the size of today's gateway each | None |
| Translate everything to Anthropic Messages inside the gateway | Yes, but only for features that translate | Large; lossy (reasoning items, custom grammars) | None |
| LiteLLM or a similar multi-provider proxy in front | No allow-list on response items (0006) | Small | Large |
| Only OpenAI-compatible Chat Completions, no Responses | Yes | Smallest | None; but OpenAI's own models and tools are moving to Responses |

## Decision

Split the gateway into a **format-neutral core** and one **wire adapter
per API format**. Start with OpenAI Responses, the format where the risky
server-side tools live; Chat Completions follows with the same adapter
interface.

### The core keeps

- The run registry and per-request run binding (`netsvc`; the run is
  resolved when the request arrives, d7caeab).
- The ledger, the budget, and the price table, keyed by provider and model.
- Draining every upstream response to its end, so a call the cell abandons
  is still metered.
- Refusing every path not served by an adapter, and holding the provider
  keys (one `Upstream` per provider). The cell still sees one gateway port.
  The adapter is chosen by path prefix, for example `/openai/v1/responses`,
  so the cell's network rules don't change.

### Each adapter supplies

| Hook | Anthropic Messages (today) | OpenAI Responses (proposed) |
|---|---|---|
| Tools that pass (allow-list) | no type, `custom`, `bash_*`, `text_editor_*`, `memory_*` | `function`, `custom`; `namespace` only if every tool in it passes. Everything else is stripped: `web_search*`, `file_search`, `code_interpreter`, `mcp`, `image_generation`, `tool_search`, the hosted `shell`, and any type added later |
| Request parameters | Remove `mcp_servers`, `container`; drop provider-feature betas | Allow-list of top-level fields. Refuse requests that use server-stored state: `previous_response_id`, `conversation`, `prompt` (stored prompts), `background`. Force `store: false`. In `include`, keep only `reasoning.encrypted_content` |
| History that is refused | `server_tool_use`, `mcp_tool_*`, `*_tool_result` other than `tool_result` | Any input item other than messages, `reasoning`, `function_call`, `function_call_output`, `custom_tool_call`, `custom_tool_call_output` (names to verify) |
| Response items that pass | `text`, `thinking`, `redacted_thinking`, `tool_use` for a tool the request carried | `message`, `reasoning`, `function_call` and `custom_tool_call` for a tool the request carried. Anything else, such as `web_search_call`, `file_search_call`, `code_interpreter_call`, `image_generation_call`, `mcp_call` or `computer_call`, ends the response |
| Stream parsing | `content_block_start` / `_delta` / `_stop`, usage in `message_start` and `message_delta` | `response.output_item.added` to check each item as it starts, argument deltas to rebuild tool input, `response.output_item.done` to record the call, final usage on `response.completed` (event names other than `output_item.*` to verify) |
| Usage to the four ledger fields | Provider fields as they are | `input_tokens` minus cached becomes input; cached tokens become cache read; `output_tokens` (reasoning included, to verify) becomes output; no separate cache-write price |
| Error the agent sees on rejection | 400 `invalid_request_error`; SSE `error` event mid-stream | The same, in OpenAI's error shape, so agents don't retry |
| Tool results recorded | `tool_result` blocks, each `tool_use_id` once | `function_call_output` and `custom_tool_call_output` items, each `call_id` once |

### Why stateless requests are required

With `previous_response_id` or `conversation`, OpenAI holds the history and
the agent sends only the new turn. The gateway then can't check the history
for provider-side items, can't see tool results that are already stored,
and can't stop a stored conversation that was started outside the run.
Requiring the full input on every call costs some input tokens, which
prompt caching mostly recovers. In exchange, the history check and the
tool-result record work the same as for Anthropic. `store: false` also
keeps run content out of the provider's storage, which matters for the
cost model's data-handling guesses.

### Chat Completions, the smaller adapter

- **Tools that pass:** `function` and `custom` only.
- **Removed or refused:** `web_search_options` is removed. Search-capable
  models are refused through the model allow-list in the price table; the
  check found `gpt-4o-search-preview` and `gpt-4o-mini-search-preview`. An
  unknown model is already charged at the highest rate; for this adapter it
  is refused instead.
- **What may come back:** assistant `content` and `tool_calls` for tools the
  request carried. A response that carries `annotations` of type
  `url_citation` used search and is rejected.
- **Metering:** the gateway forces `stream_options.include_usage: true`. The
  API reference warns that an interrupted stream can end without the usage
  chunk. The gateway reads the stream to its end, so this should not
  happen. If it does, the gateway charges an upper bound (prompt size plus
  `max_completion_tokens`) and logs a `usage-missing` event, so the run's
  budget stays conservative.

## Consequences

- **The policy stays an allow-list per format.** A new provider-side tool
  type is blocked in both formats before anyone knows it exists, which is
  the property 0006 relies on.
- **The suite extends without new properties.** The unit tests get a fake
  upstream per format with the same markers as today (server tool use,
  slow stream, rejected block). The hostile stub gets an OpenAI-format mode
  that sends `web_search` and `mcp` tools. Properties 2 and 3 are then judged
  from the same ledger events.
- **A real run needs an OpenAI key and a budget.** OpenCode can already
  reach OpenAI-format providers, so the second agent from 0015 can exercise
  the second format with only a harness variant. That run is the user's
  call: it needs a different provider account.
- **G12 needs a second source.** The reconciler (`factory/reconcile.py`)
  reads Anthropic's usage export. OpenAI's usage or cost export would need
  its own reader. Not designed here.
- **Exit path:** the hooks are pure functions, like today's
  `sanitize_request` and `check_block`, so an adapter can be lifted into
  another proxy.

## Re-evaluate when

The factory adds a second provider for real, OpenAI changes the Responses
item types, or a maintained proxy offers allow-list policy on both requests
and response items (0006).
