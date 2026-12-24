# MCP and API reference

Every capability is one set of Python functions exposed through two transports. The MCP
tool `get_context_for_task` and `POST /v1/get-context-for-task` call the same function with
the same arguments and return the same payload, so nothing can drift between them.

The MCP catalog is deliberately narrower than the REST surface. An agent chooses worse when
handed a dozen overlapping retrieval tools, so only the non-redundant ones are exposed:
`hybrid_search` covers what `semantic_search` and `find_similar_code` do, and
`get_context_for_task` covers `suggest_change_sites`, `select_repos` and `assemble_context`.
Everything left out is still available over REST.

## Connecting an agent

Install the `mcp` extra onto an interpreter the editor can spawn. The extra is pinned to
Python MCP SDK 1.x (`mcp>=1.0,<2`); 2.x removed the `list_tools` / `call_tool` decorators
`bce serve-mcp` uses.

Cursor and VS Code start the server themselves. They do **not** activate a project `.venv`,
so `bce` must be on the user PATH (or you use `uvx` as the command):

```bash
pip install "bgts-context-engine[mcp]"
bce --version   # in a new terminal, venv deactivated
```

```bash
bce serve-mcp
```

That last command is what the editor runs over stdio. It registers as `bgts-context-engine`
and prints nothing: stdout is the protocol. Do not leave a copy running in a terminal for
the IDE.

After you add or change MCP config, **restart Cursor or VS Code** (or Command Palette →
“Developer: Reload Window”). The server should appear enabled with eight tools, or ten once
indexing is enabled (see [Configuration](#configuration)).

### One-command setup: `bce cursor-init`, `claude-init`, `opencode-init`, `codex-init`, `copilot-init`

Run in the project the agent works on, pointing at the engine's `.env`:

```bash
bce --env-file /path/to/engine/.env cursor-init --repo-id my-service
bce --env-file /path/to/engine/.env claude-init --repo-id my-service
bce --env-file /path/to/engine/.env opencode-init --repo-id my-service
bce --env-file /path/to/engine/.env codex-init --repo-id my-service
bce --env-file /path/to/engine/.env copilot-init --repo-id my-service
```

| | writes | merged into existing? |
| --- | --- | --- |
| `cursor-init` | `.cursor/mcp.json` — server entry with the absolute path of this `bce`, `serve-mcp --env-file …`, `PYTHONUTF8=1`, `BCE_AGENT_MODE` | yes: other servers kept |
| | `.cursor/rules/bgts-context-engine.mdc` — `alwaysApply` rule | overwritten (ours) |
| `claude-init` | `.mcp.json` — same server entry, with `type: "stdio"` | yes |
| | `CLAUDE.md` — a section between `<!-- bgts-context-engine:begin/end -->` markers | yes: rest of the file kept |
| | `.claude/settings.json` — `UserPromptSubmit` hook running `bce precontext` (skip with `--no-hook`; `--hook-server URL` asks a server with `curl` instead), and a `PostToolUse` hook (`bce edit-hook`, skip with `--no-edit-hook`) | yes: other hooks kept |
| `opencode-init` | `opencode.json` — `mcp` entry (`type: local`, `command` array, `environment`, `timeout` 120000 ms) | yes: other servers and settings kept |
| | `AGENTS.md` — the `claude-init --no-hook` section between the same markers | yes: rest of the file kept |
| `codex-init` | `.codex/config.toml` — `[mcp_servers.bgts-context-engine]` table (`command`, `args`, `env`, `startup_timeout_sec` 60, `tool_timeout_sec` 120) | yes: other tables and comments kept |
| | `AGENTS.md` — the same section as `opencode-init` | yes: rest of the file kept |
| `copilot-init` | `.mcp.json` — the `claude-init` entry; Copilot CLI and VS Code both read this file | yes: other servers kept |
| | `.github/copilot-instructions.md` — the `claude-init --no-hook` section between the same markers | yes: rest of the file kept |

Codex loads a project `.codex/config.toml` only after you trust the project (`codex` asks on
first start; `codex mcp list` then shows the server). Copilot CLI loads a project `.mcp.json`
only in a trusted folder; in prompt mode (`copilot -p`) an untrusted folder needs
`GITHUB_COPILOT_PROMPT_MODE_WORKSPACE_MCP=true`. Claude Code and Copilot share `.mcp.json`,
and OpenCode and Codex share the `AGENTS.md` section, so the last init run writes the one
copy. Codex's defaults (10 s to start, 60 s per tool call) are raised because the server
loads its encoder at start-up and a cold `get_context_for_task` can take longer than a
minute.

Options: `--project DIR` (default `.`), `--repo-id ID` (repeatable; default: the directory
name — must match the name the repository was indexed under), `--env-file PATH` (default:
`bce --env-file` / `BCE_ENV_FILE`, then `<project>/.env`, then `./.env`; without one the
server reads `BCE_*` from the editor's environment and the command says so), `--bce-command`
(default: the running `bce`), `--mode hint|trust` (the [agent mode](#agent-mode); default: the
value already in the config, else `hint`). The commands are idempotent.

### Agent mode

The agent benchmark measured two ways of using the `get_context_for_task` answer, and the
server offers both. `BCE_AGENT_MODE` picks one:

| `BCE_AGENT_MODE` | | the agent… |
| --- | --- | --- |
| `hint` (default) | starting point | designs the change from the code under "Primary edit targets", reads only the ranges the answer leaves out (never whole files), opens the files "Gaps" names for uncovered identifiers, and searches as usual for anything else it needs; "Gaps" lists what the engine knows the answer lacks |
| `trust` | localize-only, for benchmarks | takes the answer's files (primary and related) as the set of locations, opens them directly and does not search the tree; it says so when they do not cover the task. It measures the engine's localisation alone |

The init commands write the mode into the server entry's environment block, which is the
switch:

```json
"env": { "PYTHONUTF8": "1", "BCE_AGENT_MODE": "hint" }
```

(`environment` in `opencode.json`; `env = { … }` in `.codex/config.toml`). Change the value and reload the MCP server; rerunning
an init command keeps it. The server reads the mode once at startup and states that mode's
steps in three places the agent sees: the server instructions, the end of the
`get_context_for_task` description, and `payload.workflow` (`mode`, `label`, `steps`) in
every answer. The rule and the `CLAUDE.md` / `AGENTS.md` / `copilot-instructions.md` section carry no search policy of
their own; they tell the agent to follow `payload.workflow`, so a switch needs no rewrite.
Under Claude Code the `bce precontext` hook reads the mode from the session's `.mcp.json`
and ends its block with the same steps. An unknown value fails the server start.

On 600 tasks across 12 repositories (Cursor CLI, `local_bench/agent_mcp_bench`, file
localisation), `hint` found 92.9 % of the files at 59k tokens per run and `trust` 92.3 % at
45k, against 95.6 % at 264k for the CLI alone. In 583 of the 600 `hint` runs the engine
reported nothing missing and the agent searched no further.

**Why a rule and a hook, not just the server.** In the agent benchmark (a Cursor CLI agent
on 14 tasks against a React/TypeScript codebase, plain vs. with the engine) the server alone made
things worse: the agent asked the graph late, after a round of grep, or asked it eight times
per task. Two changes turned that around — a rule that says *call it first, treat `file:line`
as a verified location, do not edit a file because it was listed*, and handing the agent the
graph's answer before its first turn. With both, on 14 tasks against the same model and
machine: total tokens −20 %, grep/glob output −46 %, model turns −13 %, 73/73 checks passed
against 72/73 for the plain agent, with 23 % fewer lines changed.

The hook is Claude Code only. Its `UserPromptSubmit` event accepts `additionalContext`;
Cursor's `beforeSubmitPrompt` can only allow or block a prompt, so under Cursor the rule
carries the whole instruction and the agent makes the one call itself. `bce precontext`
reads the hook JSON on stdin, runs `get_context_for_task` once for the prompt (skipping
prompts under 20 characters and slash commands), and prints the context block capped at
Claude Code's 10 000-character limit. If a database connection fails or reaches its
connection timeout, the hook skips context and lets the prompt proceed. Connections time
out after 5 seconds by default; see `BCE_DB_CONNECT_TIMEOUT` in [database settings](deployment.md#database).
This setting does not limit how long a query takes after connecting. `bce precontext --task "…"`
prints the same block for inspection.

A client without database access (a container, a laptop against a team server) can get the
block from a server instead: `POST /v1/precontext` on `bce serve` and on `bce serve-mcp
--transport http` (same bearer token) takes the hook JSON and answers with the hook response,
applying the character cap itself; the server's `BCE_AGENT_MODE` sets the workflow unless the
request passes `?mode=`. `bce precontext --server URL [--token T]` forwards the hook there, and
`bce claude-init --hook-server URL [--hook-token-env VAR]` writes a plain `curl` hook, so the
client needs no install at all.

Once the agent edits a file, the line numbers and code the engine shows for it are those of
the indexed text. The `PostToolUse` hook (`bce edit-hook`, no database) notes that once per
file and session, after the first `Edit`/`Write`/`MultiEdit`/`NotebookEdit`; it records the
edits in `.bce/session_edits`.

### Manual configuration

**Cursor** — `~/.cursor/mcp.json` for every project, or a local `.cursor/mcp.json` (the
`.cursor/` directory is gitignored):

```json
{
  "mcpServers": {
    "bgts-context-engine": {
      "command": "bce",
      "args": ["serve-mcp", "--env-file", "C:/path/to/project/.env"],
      "env": { "BCE_AGENT_MODE": "hint" }
    }
  }
}
```

**VS Code** — user MCP settings, or a project `.vscode/mcp.json` (also gitignored):

```json
{
  "servers": {
    "bgts-context-engine": {
      "type": "stdio",
      "command": "bce",
      "args": ["serve-mcp", "--env-file", "/path/to/project/.env"]
    }
  }
}
```

## Configuration

The editor starts the server from its own working directory, not the project directory, so a
bare `.env` is never found. Point at it explicitly with `--env-file` (above), or the
`BCE_ENV_FILE` environment variable, or list the individual variables in the `env` block:

```json
"env": { "BCE_DB_HOST": "localhost", "BCE_DB_NAME": "bce", "BCE_DB_PASSWORD": "..." }
```

Prefer `--env-file`: `mcp.json` is a config file people share and paste into issues, and the
engine needs real secrets (`BCE_VOYAGE_API_KEY`, `BCE_BITBUCKET_TOKEN`, the database
password). Every `bce` command takes it before the command name (`bce --env-file PATH index
…`), and `serve-mcp` also takes it after, since that is the form an MCP config reads
naturally. So the shell and the editor read one file.

The variables that matter for MCP:

| Variable | |
| --- | --- |
| `BCE_DB_*` | database connection; without it the server starts but every tool fails |
| `BCE_EMBEDDING_PROVIDER` | `hashing` (offline default), `voyage` or `openai` (OpenAI-compatible server, e.g. vLLM) |
| `BCE_EMBEDDING_MODEL` / `BCE_EMBEDDING_DIM` | pinned together as the stored model id; a change is a re-index (`bce migrate --reset-embeddings`) |
| `BCE_VOYAGE_API_KEY` | required when the provider is `voyage` |
| `BCE_EMBEDDING_BASE_URL` | the server URL when the provider is `openai` |
| `BCE_EMBEDDING_API_KEY` | `openai` only; leave empty for a local server that does not check one |
| `BCE_MCP_ALLOW_WRITE` | `false` by default; `true` adds the two indexing tools |
| `BCE_MCP_TOOLSET` | `minimal` (default): `get_context_for_task` + `inspect_symbol_graph` with short schemas (about 300 tokens together); `full`: also `hybrid_search` and the `symbol_id`-based graph tools. Every advertised schema is in the agent's context on every turn |
| `BCE_MCP_TOOLS` | comma-separated names to advertise instead of the toolset (default: empty, the toolset decides). Unknown names fail at startup. |
| `BCE_MCP_VIEW` | the `get_context_for_task` answer when a call names no `view`: `compact` (default), `locate` or `debug` |
| `BCE_AGENT_MODE` | `hint` (default) or `trust`: the workflow every answer states in `payload.workflow`; see [Agent mode](#agent-mode). The init commands set it in the MCP config, which overrides the `.env` |
| `BCE_MCP_HTTP_TOKEN` | `--transport http` only: comma-separated bearer tokens; without one the server binds to loopback only. See [Over HTTP](#over-http) |
| `BCE_MCP_HTTP_ALLOWED_HOSTS` / `_ORIGINS` | `--transport http` only: accepted `Host` / `Origin` headers (`name:*` = any port) |
| `BCE_SELECTOR` | context selector for `get_context_for_task`: `off` (default, the raw ranking), `jev`, `decider-2b` or `decider-4b`. See [docs/selector.md](selector.md) |
| `OPENROUTER_API_KEY` | Jev's key when `BCE_SELECTOR=jev` |
| `BCE_SELECTOR_URL` | the decider server (`http://<host>:<port>/v1/systemone`), or TypeSafe's own API for Jev |

The encoder is built once at startup rather than on the first search. It pulls in numpy, and
loading that lazily inside a tool call can stall for minutes on Windows; paying it during
startup costs a few seconds there instead. A provider that is misconfigured is reported on
stderr and leaves the graph tools working — only the search tools fail, and they say why.

If the status stays disconnected, the editor cannot resolve `bce`. Confirm `where bce` /
`command -v bce` outside the venv, then restart the IDE. Without a global install:

```json
"command": "uvx",
"args": ["--from", "bgts-context-engine[mcp]", "bce", "serve-mcp"]
```

The database must be reachable and at least one repository indexed. The stdio server runs
as the system principal and can see every indexed repository, so run one process per trust
boundary.

### Over HTTP

`bce serve-mcp --transport http` serves the same tools over MCP streamable HTTP, so one
long-running engine can serve agents in other processes or containers (a benchmark sidecar,
a team server):

```bash
BCE_MCP_HTTP_TOKEN=$(openssl rand -hex 32) bce serve-mcp --transport http --host 0.0.0.0 --port 8765
```

The client points at the URL and sends the token, e.g. in `.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "bgts-context-engine": {
      "url": "http://bce-host:8765/mcp",
      "headers": { "Authorization": "Bearer <token>" }
    }
  }
}
```

- Every request except `GET /healthz` needs `Authorization: Bearer <token>`; a miss is a 401.
  `BCE_MCP_HTTP_TOKEN` takes several comma-separated tokens, so one can be rotated without
  downtime.
- Without a token the server binds to loopback only: any other `--host` fails at startup.
  On loopback it then accepts only loopback `Host` and `Origin` headers, so a web page cannot
  reach it through DNS rebinding. With a token, set `BCE_MCP_HTTP_ALLOWED_HOSTS` /
  `BCE_MCP_HTTP_ALLOWED_ORIGINS` to enforce the same check (`name:*` allows any port).
- The catalog is the stdio one, read-only unless `BCE_MCP_ALLOW_WRITE` is on, and the server
  sees every indexed repository, as over stdio.
- There is no TLS: put a reverse proxy in front of anything that leaves a private network.

## Tools

By default (`BCE_MCP_TOOLSET=minimal`) two read-only tools: `get_context_for_task` and
`inspect_symbol_graph`. `BCE_MCP_TOOLSET=full` adds the other retrieval tools below;
`BCE_MCP_ALLOW_WRITE=true` adds the indexing tools. Every one accepts an optional `locale` and
returns the same envelope.

### Retrieval

| Tool | Required | Optional | Returns |
| --- | --- | --- | --- |
| `get_context_for_task` | `task_text` | see below | `anchors`, `context`, `coverage` |
| `inspect_symbol_graph` | `query` | `mode` (`definition`), `repo_ids`, `max_tokens` | Markdown (JSON with `view=debug`); see below |
| `hybrid_search` | `query` | `repo_ids`, `limit` (10, max 100) | `candidates`, `model`, `weights_version` |
| `resolve_symbol` | `name` | `repo_id` | `matches`, `indexed_at_commit` |
| `find_references` | `symbol_id` | | `references` with file, line, edge type, `ref_kind`, provenance |
| `get_call_graph` | `symbol_id` | `hops` (1, max 10), `direction` (`both`) | `callers`, `callees` |
| `expand_blast_radius` | `target_symbols` | | the impact surface of changing them |

`hybrid_search` blends lexical and vector hits at a fixed 0.55 / 0.45 with an exact-name
boost, so a symbol whose name matches the query is never beaten by something that merely
reads similarly — the failure mode pure vector search is prone to.

`resolve_symbol` turns a name from a bug report into the `symbol_id` the graph tools take.
Those tools either find the answer or say they did not.

### `inspect_symbol_graph`

One graph question about one symbol, asked the way an agent has it in hand, answered with code
it can open:

- `query`: a name (`check_token`), a member (`Session.refresh`, `Session::refresh`), a position
  (`app/auth.py:42`), or for `mode=impact` a unified diff or `path:L10-L20` ranges.
- `mode`: `definition` (the numbered declaration; long ones windowed, classes as skeletons),
  `callers` / `references` (each calling symbol with the lines around the call), `callees`, or
  `impact` (the symbols the change touches, the symbols that call, reference or extend them -
  two hops - and the tests to run).

A name several production symbols share answers with the candidates, each as a `path:line`
query that names one of them. The same tool is `bce inspect QUERY --mode MODE` on the command
line and `POST /v1/inspect-symbol-graph` over REST.

### Indexing

Only advertised when `BCE_MCP_ALLOW_WRITE=true`; calling one otherwise returns an error
naming the variable. A full index outlives any agent's tool-call timeout, so these enqueue a
job and return it immediately.

| Tool | Required | Optional |
| --- | --- | --- |
| `index_repo` | `repo_path`, `name` | `commit` |
| `reindex_repo` | `repo_path`, `name` | `since_commit`, `to_commit` (`HEAD`) |
| `get_index_job` | `job_id` | |
| `list_index_jobs` | | `status`, `repo`, `limit` (50) |

`get_index_job` and `list_index_jobs` are read-only and always available, so an agent can
watch jobs that REST enqueued.

With writes enabled the MCP process runs its own job workers, so queued indexing progresses
without a separate `bce serve`. The queue claims rows with `FOR UPDATE SKIP LOCKED`, so
running both an API server and an MCP server against one database is safe. Those workers
claim `index` and `reindex` jobs only: a clone that REST enqueued waits for `bce serve`
rather than running inside an editor-spawned process. Poll
`get_index_job` until `status` leaves `pending`/`running`; `result` then holds the same
summary the REST endpoints return, or `error` explains the failure.

These cover local working trees only. Cloning a remote repository needs its own credentials
and is a deployment task rather than something an editor-spawned agent should reach for, so
it stays on `POST /v1/index-remote`, `POST /v1/jobs/index-remote` and `bce index-remote`.

### `get_context_for_task` options

This is the tool an agent should reach for first. Full options:

| Field | Default | |
| --- | --- | --- |
| `task_text` | required | the task in prose |
| `task_id` | `null` | for audit correlation and history lookup |
| `max_candidates` | `50` with the selector, `20` without | how many ranked symbols to consider (K). Leave it unset: with the context selector on the server ranks 50 and cuts them down; without it, 20 is where recall@K flattened in the retrieval benchmarks for both fitted profiles |
| `max_tokens` | `1500` | budget for the assembled context. Kept short because an agent re-sends it on every turn; raise it for longer snippets |
| `commit` | `null` | pin the answer to a commit |
| `repo_ids` | `null` | restrict to these repositories |
| `explicit_symbols` | `null` | symbol names you already know are relevant |
| `route_paths` | `null` | HTTP paths from a stack trace or bug report |
| `history_file_ids` | `null` | files previous work on this task touched |
| `component_repo_ids` | `null` | repository hints from issue-tracker metadata |
| `semantic_candidates` | `null` | pre-computed anchor symbol ids |
| `auto_semantic` | `true` | let the engine run its own vector search for anchors |

The hint fields are the highest-leverage thing available to a caller. Passing one known
symbol name in `explicit_symbols`, or the route path from a stack trace in `route_paths`,
converts a guess into a certainty and typically moves the reported confidence a whole
level. If your agent already parsed a traceback, forward it.

`commit` matters for reproducibility: pin it and the response tells you, through
`commit_mismatch`, whether the index actually covers that commit.

When the server has the context selector on, the K ranked candidates are tiered before
assembly: the files the task most likely edits keep their symbols, likely-related files
become one `stub` line each, the rest is dropped
([docs/retrieval.md](retrieval.md#context-selection-optional)). It is server configuration
(`BCE_SELECTOR`, [docs/selector.md](selector.md)), not a request field, and it is why
`max_candidates` defaults to 50 when it is on: the selector was fitted on a K=50 net. The MCP
server logs the active selector to stderr at startup (`context selector: …`).

Layer-3 tools apply the repository scope filter when a user id is supplied
programmatically. The stdio server does not supply one.

## Response envelope

```json
{
  "tool": "get_context_for_task",
  "payload": { "...": "language-neutral; deterministic unless the context selector ran" },
  "message": "Assembled 8 symbols (2913 tokens), confidence: high.",
  "locale": "en"
}
```

`payload` is the contract. It never changes with locale and is what an agent should read.
`message` is human-readable prose for logs and UIs, translated according to `locale`, and
should not be parsed.

A `get_context_for_task` envelope also carries `timings`: the wall time of each stage in
milliseconds (`encode`, the query embedding's provider round trip, 0 when it came from the
per-process cache; `semantic`, the nearest-symbol search plus any wait for that embedding;
`anchors`, which includes it; `expand`, `candidates`, `score`, `narrow` and `retrieve`, which
spans them; `enrich`, `selector`, `assemble`, `identifiers`, `evidence`, `tests`, `gaps`;
`total`). It sits beside the payload because it differs from run to run. `view=debug` returns
it, `bce context --view debug` prints it on stderr, and the MCP server adds it, with `render`
(the Markdown rendering), to its `mcp tool call` log line.

A `get_context_for_task` payload contains:

- **`anchors`** — `symbol_id` → the sources that nominated it (`explicit`, `history`,
  `lexical`, `semantic`). Reading this tells you *why* the engine looked where it did.
- **`context`** — `items` plus `used_tokens`, `budget`, `included` and `skipped`. Each item
  has `symbol_id`, `repo_id`, `detail_level`, `graph_distance`, `score`, `tokens`,
  `content` and, where the graph knows them, `name`, `kind`, `file_id` and `line` (so an
  agent opens the file directly instead of searching for the symbol). A non-zero `skipped` means relevant symbols were dropped for budget; raise
  `max_tokens` or lower `max_candidates`. When the selector ran, items also carry `tier`
  (`full`: read these first; `stub`: one line `path - N candidate symbol(s): …`, open the file
  only if the full tier does not cover the task), `file_relevance` (the model's probability
  that the task edits the file) and, on full items, `symbol_relevance` (0 unrelated … 3 must
  change).
- **`coverage`** — the trust report, ending in `confidence` of `high`, `medium` or `low`, or
  `unsupported` when the index parses less than 20 % of the repository's code files.
  See [docs/retrieval.md](retrieval.md#7-coverage-and-confidence). Treat `low` as a signal
  to ask a clarifying question rather than to start editing, and `unsupported` as "search
  natively". `coverage.index` (from the index report, see `bce doctor`) gives the code files,
  the parsed ones, their `ratio` and the `unparsed` languages with their main directories;
  `partial` (under 95 % parsed) sets `coverage.state` to `unknown` and adds a Gaps line.
  `coverage.selector` is present
  when the selector ran: `method` (`jev`, `decider-2b`, `decider-4b`), `served_model`,
  `status` (`ok`, `partial`, `error` — the items are then the raw ranking), tier counts, `ms`
  and, for Jev, `cost_usd`.
- **`files`** — one entry per file of the answer (`path`, `tier`, `relevance`, `why`), and
  **`candidates`** — files the selector left out (paths only). `coverage.unresolved_identifiers`
  names identifiers of the task the answer does not cover, each with the files defining it;
  `coverage.likely_incomplete` folds that with the selector's failure modes.
  `coverage.gaps` holds what the index is known not to cover: `unknown_identifiers` (names
  the task's prose uses that no indexed symbol has), `unsupported_paths` (source files the task
  names that have no indexed symbols, `reason` `language` or `missing`; docs and configs are
  not reported), `truncated_evidence`, `missing_tests` and `semantic_degraded`;
  `coverage.state` is `unknown` when the task names a source file in a language no installed
  parser handles or the semantic channel did not contribute, else `known`.
- **`evidence`** — the code spans the compact view shows, with `start`/`end`, `complete`,
  `content_hash` and the commit they were indexed at; **`tests`** — up to two existing test
  files of the edit targets (found through the graph's call/reference edges and the language's
  test-file naming), each with its test symbols and their line ranges.
- **`workflow`** — MCP only: the [agent mode](#agent-mode) and its numbered steps.

## REST endpoints

`bce serve`, then OpenAPI at `/docs`.

### Layer 1 (GET)

| Path | Query |
| --- | --- |
| `/v1/resolve-symbol` | `name`, `repo` |
| `/v1/find-references` | `symbol_id` |
| `/v1/find-implementers` | `symbol_id` |
| `/v1/get-call-graph` | `symbol_id`, `hops` (1–10), `direction` (`callers`/`callees`/`both`) |
| `/v1/get-dependencies` | `file_id`, `transitive` |
| `/v1/get-type-hierarchy` | `symbol_id` |

### Layer 2 (POST)

`/v1/semantic-search`, `/v1/hybrid-search` with `{query, repo_ids, limit}`;
`/v1/find-similar-code` with `{code, repo_ids, limit}`.

### Layer 3 (POST)

`/v1/get-context-for-task`, `/v1/suggest-change-sites`, `/v1/expand-blast-radius`,
`/v1/select-repos`, `/v1/assemble-context`. These are the only endpoints that apply the
`X-BCE-User` scope filter.

### Indexing

Synchronous `POST /v1/index`, `/v1/index-remote`, `/v1/reindex`, or the queue:
`POST /v1/jobs/index`, `/v1/jobs/index-remote`, `/v1/jobs/reindex` returning 202, with
`GET /v1/jobs`, `GET /v1/jobs/{job_id}` and `POST /v1/jobs/{job_id}/cancel`. Prefer the
queue for anything large; see [docs/deployment.md](deployment.md#indexing-large-repositories).

### Meta and UI

`GET /healthz` reports database reachability and returns 503 when it is unavailable.
`GET /v1/languages` lists supported languages and extensions without touching the
database.

The `/v1/ui/*` endpoints back the web interface: `config`, `repos`, `stats`, `graph`,
`node`, `neighbors`, `search`, and `POST /v1/ui/context-trace`, which replays the retrieval
pipeline stage by stage for the trace player. They return flat JSON rather than the tool
envelope, and **none of them apply scope filtering**.

## Headers

| Header | Effect |
| --- | --- |
| `X-BCE-User` | Names the user whose `scopes` rows filter Layer-3 results. Absent means unrestricted. |
| `Accept-Language` | Locale for `message`; `?locale=` takes precedence. |

There is no built-in authentication. `X-BCE-User` is trusted exactly as received, so
whatever sits in front of the engine must authenticate the user and overwrite the header.

## CLI

| Command | |
| --- | --- |
| `bce migrate` | apply pending migrations |
| `bce index --repo P --name N [--report]` | full-index a local repository; `--report` prints the index quality report |
| `bce doctor [--repo N] [--json]` | database, migrations, parsers, embedding and retrieval settings, and each repository's index report (code files per language and how many were parsed, parse errors, symbols, resolved cross-file references, SCIP); exits 1 when the database is unreachable or migrations are pending |
| `bce index-remote --url U [--name N] [--branch B]` | clone and index a remote repository |
| `bce reindex --repo P --name N [--since C] [--to HEAD]` | incremental re-index from git diff |
| `bce resolve-symbol --name N [--repo R]` | Layer 1 from the shell |
| `bce find-references --symbol-id S` | Layer 1 from the shell |
| `bce context --task T [--max-tokens 1500] [--max-candidates K] [--no-select]` | Layer 3 from the shell; K defaults to 50 with the context selector, 20 without; `--no-select` skips the selector and returns the raw ranking |
| `bce precontext --task T [--repo-id R] [--mode M]` | the compact context block an agent prompt carries; without `--task` it is a Claude Code `UserPromptSubmit` hook (`--server URL [--token T]`: computed by that server) |
| `bce cursor-init [--project DIR] [--repo-id R] [--env-file PATH] [--mode M]` | write `.cursor/mcp.json` + the agent rule into a project |
| `bce claude-init [--project DIR] [--repo-id R] [--env-file PATH] [--no-hook] [--hook-server URL] [--no-edit-hook] [--mode M]` | write `.mcp.json`, a `CLAUDE.md` section, the pre-context hook and the edited-file hook |
| `bce inspect QUERY [--mode M] [--repo R]` | the `inspect_symbol_graph` answer (`-` reads a diff from stdin) |
| `bce edit-hook` | the Claude Code `PostToolUse` hook that flags edited files as newer than the index |
| `bce opencode-init [--project DIR] [--repo-id R] [--env-file PATH] [--mode M]` | write the `opencode.json` `mcp` entry + an `AGENTS.md` section |
| `bce codex-init [--project DIR] [--repo-id R] [--env-file PATH] [--mode M]` | write the `.codex/config.toml` `mcp_servers` table + an `AGENTS.md` section |
| `bce copilot-init [--project DIR] [--repo-id R] [--env-file PATH] [--mode M]` | write `.mcp.json` + a `.github/copilot-instructions.md` section |
| `bce bench --cases F [--out F] [--determinism-runs 3]` | benchmark report as JSON |
| `bce languages` | list supported languages; needs no database |
| `bce serve [--host] [--port] [--reload] [--no-ui] [--env-file PATH]` | REST API and web UI |
| `bce serve-mcp [--env-file PATH]` | MCP over stdio; needs `[mcp]`, PATH-visible `bce`, IDE restart |
| `bce serve-mcp --transport http [--host 127.0.0.1] [--port 8765] [--path /mcp]` | MCP over streamable HTTP; off loopback needs `BCE_MCP_HTTP_TOKEN` |
| `bce --env-file PATH <command>` | load configuration from an explicit `.env` (any command) |
| `bce --version` | version, for bug reports |

Every command prints the human-readable message followed by the JSON payload, so output
pipes into `jq` while staying readable.
