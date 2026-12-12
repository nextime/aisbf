# Claude and Codex through their CLIs, and the free endpoint catalog

The `claude` and `codex` providers can send requests through the official CLIs (`claude -p`,
`codex exec`) instead of calling the HTTP APIs directly. The CLI can run in one of two places,
chosen per provider under **Where Claude runs** / **Where Codex runs** in the dashboard:

| Mode | Where the CLI runs | Whose login | Config |
|---|---|---|---|
| CLI on the server | the AISBF host | the provider's OAuth2 login in AISBF | `claude_config.use_cli_mode` / `codex_config.use_cli_mode` (shown when the binary is on the server's PATH) |
| CLI on your computer (bridge) | your own machine, via `aisbf-bridge` | the CLI's own login on that machine | `claude_config.bridge_mode` / `codex_config.bridge_mode` |

## Bridge mode (CLI on your computer)

`aisbf-bridge` runs next to a logged-in CLI and connects **outbound** to AISBF over WSS, using
the same broker as CoderAI. It works behind NAT, and your Claude or ChatGPT credentials never
leave your machine: the server holds only a registration token for the bridge.

```
client app ──> AISBF ──(WSS broker)──> aisbf-bridge ──> claude -p / codex exec (your plan)
```

### Setup

1. In the dashboard (admin **Providers** or the user **My Providers** page), open a Claude or
   Codex provider. Choose **On your own computer (aisbf-bridge)** and save. Saving generates the
   registration token.
2. On the computer with the subscription:
   ```bash
   pip install aisbf                 # provides the aisbf-bridge command
   claude        # or: codex login   # log in once
   export AISBF_BRIDGE_TOKEN='<registration token>'
   aisbf-bridge claude --server https://your-aisbf --provider-id <provider id> [--username <you>]
   aisbf-bridge codex  --server https://your-aisbf --provider-id <provider id> [--username <you>]
   ```
   The provider page shows this command already filled in. Leave out `--username` for
   admin (global) providers and use your AISBF username for your own providers.
3. The provider shows **Online** once the bridge registers. Use it like any other provider,
   e.g. `<provider id>/sonnet` or `<provider id>/gpt-5.5`.

The client needs only Python 3.8+ and `websockets`. It does not import the AISBF server.

### Options

| Option | Default | Meaning |
|---|---|---|
| `--max-concurrency N` | 4 | Requests run in parallel on this machine; extra ones wait in a local queue |
| `--models a,b` | claude: `opus,sonnet,haiku`; codex: the CLI's model catalog | Model IDs to advertise |
| `--discover-models` | off | claude only: ask the CLI for its model list (costs one request; the result is cached) |
| `--claude-bin` / `--codex-bin` | found on PATH | CLI executable |
| `--client-id ID` | provider ID | Must match the provider's Client ID |
| `--insecure` | off | Skip TLS verification (self-signed test servers only) |

Every option can also be set as an `AISBF_BRIDGE_*` environment variable (for example
`AISBF_BRIDGE_SERVER` or `AISBF_BRIDGE_MAX_CONCURRENCY`). Pass the token through the
environment rather than argv, where other local users can see it.

## CLI on the server

- **Claude**: as before, with **Use Claude CLI mode**. AISBF writes the provider's credentials
  to a private `CLAUDE_CONFIG_DIR` for each user.
- **Codex**: tick **Use the codex CLI** (shown when `codex` is on the server's PATH). Each request
  gets a private `CODEX_HOME` with the provider's OAuth tokens as `auth.json`, which is deleted
  afterwards. Tokens are refreshed *before* the CLI starts, and any tokens the CLI rotates are
  saved back to AISBF. OpenAI rotates the refresh token on each refresh, so without the
  copy-back the token AISBF has stored would be revoked. API-key Codex providers keep using
  the HTTP API.

## How the CLIs are driven

- One subprocess per request, so parallel requests never block each other.
- **claude**: `claude -p --input-format stream-json --output-format stream-json`, with built-in
  tools disabled. Streaming is token by token.
- **codex**: `codex exec --json --ephemeral --ignore-user-config --sandbox read-only` in an empty
  temporary directory with `approval_policy=never`. The system prompt is passed as
  `developer_instructions`. Codex reports a message only when it is complete, so streaming
  arrives one message at a time rather than token by token. Codex's own shell, file and search
  actions are not passed to the client. Models come from `codex debug models`, which spends no
  request.
- **Tool calling**: the caller's tools are served to either CLI by an MCP shim
  (`aisbf_bridge/claude_mcp_shim.py`). When the model calls one, the turn ends and the call is
  returned to the client as OpenAI `tool_calls`.
- While a bridge is offline, AISBF holds requests for up to 30 s
  (`coderai_config.broker_queue_timeout_seconds`) before failing them over.

### Code layout

- `aisbf_bridge/claude_runner.py`, `aisbf_bridge/codex_runner.py`: stdlib-only CLI runners,
  shared by the bridge and by the server providers (`ClaudeProviderHandler` and
  `CodexProviderHandler` inherit them).
- `aisbf/providers/local_bridge.py`: `LocalBridgeProviderHandler`, the broker transport.
  `get_provider_handler()` selects it when `<type>_config.bridge_mode` is set.
- `aisbf/broker_types.py`: decides which provider configs are served over the broker.
  Broker settings (token, client ID, session status) are stored in the provider's
  `coderai_config`.

## Free endpoint catalog

When adding a provider, the form offers **Start from a free endpoint**: a searchable list of
free, OpenAI-compatible LLM APIs taken from public lists. Choosing one fills in the provider
type, using a pre-configured type such as `groq` or `openrouter` when the endpoint matches
one, along with the endpoint, the free models with their context sizes, and a client rate
limit parsed from the published RPM. You still add an API key where the service requires
sign-up.

- Source: [nejib1/Free-LLM](https://github.com/nejib1/Free-LLM) `data/providers.json` (MIT),
  with a jsDelivr mirror as fallback. Only hosted, OpenAI-compatible endpoints with chat
  models are listed.
- Caching: 24 h in memory and in `~/.aisbf/free_catalog.json`. If a refresh fails, the last
  good copy is served. Admins can force a refresh with `GET /dashboard/api/free-catalog?refresh=true`.
- Sources can be overridden with `AISBF_FREE_CATALOG_SOURCES="free-llm=<url>,free-llm=<mirror>"`.
  To add another list format, add a normalizer to `NORMALIZERS` in `aisbf/free_catalog.py`.

## freebuff — evaluated, not integrated (door left open)

freebuff was considered as a provider and deliberately left out for now. Its
free models are funded by ads shown in the interactive CLI, and the official
`@codebuff/sdk` does not expose those ad-funded models — only paid ones. The
only way to reach the free models programmatically would be to impersonate the
signed CLI client and skip its session-admission and ad surface, which defeats
the mechanism that makes those models free. AISBF does not do that.

The door stays open for a legitimate path. freebuff becomes a candidate again
if any of these hold:

- `@codebuff/sdk` (or a documented HTTP API) starts exposing the free, ad-funded
  models to headless clients — then add a normal provider handler against it.
- freebuff ships an API key / OAuth flow we are licensed to use.
- You obtain written permission from freebuff to access the free tier
  programmatically.

Any of these would be an ordinary provider integration (like the catalog
entries in `aisbf/free_catalog.py`), not a client-impersonation bridge.
