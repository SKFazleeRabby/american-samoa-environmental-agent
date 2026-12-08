# American Samoa Environmental Agent

An AI-powered environmental intelligence platform for American Samoa, combining monitoring data and scientific literature for conversational data exploration, analysis, interactive visualization, and evidence-based insights. The agent uses observations from PostgreSQL and returns charts as Plotly JSON for rendering in a client.

## What you can do

- Discover weather stations and other station categories, resolve station codes, and list available variables and units.
- Retrieve observations by station, variable, and date range. The MCP server also provides latest readings, summaries, station comparisons, and extrema.
- Ask for a daily chart, such as temperature over time or the relationship between temperature and humidity. The visualization agent groups readings by the station's local date and pairs two variables on days with observations for both.

## How it works

The LangGraph chat workflow routes requests to conversation, data exploration, analysis, or visualization and keeps in-memory conversation history. The FastMCP server provides tools to query PostgreSQL through SQLAlchemy and generate charts.

The visualization agent uses MCP to look up stations and variables, retrieve observations, and send prepared rows to the visualization service. The service uses pandas and Plotly to build the figure and returns serialized JSON.

## Set up locally

### Run the full application with Docker

With Docker running and your existing `.env`, historical CSVs and reference corpus
configured, start the frontend, API, MCP, database, initialization jobs and pgAdmin:

```sh
docker compose up -d --build
```

Open **http://localhost:8080** after initialization completes. The frontend is a
production Vite build served by Nginx; `/api` requests are forwarded internally to
FastAPI, so the browser needs no backend URL or credentials. `FRONTEND_PORT`
(default 8080) and `FRONTEND_BIND_ADDRESS` (default `0.0.0.0`) control the published
web address. On a server, use its hostname/IP with that port. Configure HTTPS at
your deployment's ingress when exposing the app publicly.

```sh
docker compose ps -a
docker compose logs -f frontend api rag-init
```

The import and RAG jobs exit successfully when complete; database, MCP, API,
frontend and pgAdmin remain running. Provider credentials and the configured
embedding service are still required. No local Python, Node.js or pnpm installation
is needed for this Docker workflow. `docker compose down` stops the stack while
preserving its named database volumes.

### Host development

You need Python 3.14, [uv](https://docs.astral.sh/uv/), a populated PostgreSQL database, and a supported model provider. To create a local TimescaleDB database and import the supplied historical CSVs, follow the [database setup and gap-download instructions](docs/database-ingestion.md). The ingestion scripts use the application's existing [table definitions](src/ai_drought_agent/app/database/models.py).

With Docker running, set `db_password`, `HCDP_API`, and `PGADMIN_DEFAULT_PASSWORD`
in `.env`, then start the database, pgAdmin and data initialization from the root:

```sh
docker compose up -d --build db ingest gap-fill rag-init pgadmin
docker compose logs -f ingest gap-fill rag-init
```

PostgreSQL and [pgAdmin](http://localhost:5050) remain live after the import and gap
jobs finish. Run `docker compose ps -a` to inspect health and job exit statuses.
pgAdmin uses `PGADMIN_DEFAULT_EMAIL` / `PGADMIN_DEFAULT_PASSWORD` for its web login;
the saved **Drought Database** connection uses your `db_user` / `db_password`.

Initial table creation also installs pgvector and creates the RAG tables. When
`RAG_ENABLED=true`, the `rag-init` job indexes complete PDFs after `ingest` succeeds.
Unchanged documents are skipped on subsequent starts. Configure the embedding
endpoint, key, model and dimensions in `.env`; no separate RAG setup command is needed.
For a host Ollama server, set `RAG_EMBEDDING_BASE_URL=http://localhost:11434/v1`,
`RAG_DOCKER_EMBEDDING_BASE_URL=http://host.docker.internal:11434/v1`,
`RAG_EMBEDDING_API_KEY=ollama-local`, `RAG_EMBEDDING_MODEL=nomic-embed-text` and
`RAG_EMBEDDING_DIMENSIONS=768`. The host server must be reachable from Docker and
have that model installed. In production, configure your reachable HTTPS embedding
service instead. Mount the corpus/manifest at `RAG_CORPUS_ROOT`; reports are saved
under `.rag/`. The host and Docker aliases for the same local model share an index.

From the repository root, install the locked dependencies and copy the environment template:

```powershell
uv sync --locked
Copy-Item .env.example .env
```

On macOS or Linux, use `cp .env.example .env` for the second command. Edit `.env` with these values:

| Setting | Value |
| --- | --- |
| `DATABASE_URL` or `db_*` | Supply a PostgreSQL URL, or leave it blank and set `db_name`, `db_user`, `db_password`, `db_host`, and `db_port`. The application and ingestion scripts share these settings. |
| `MODEL_PROVIDER` | Optional fallback provider, defaulting to `jetstream` when absent or blank. Tier-specific providers take precedence. Supports `ollama` and LangChain provider identifiers such as `openai`. |
| `LOW_MODEL_PROVIDER`, `MEDIUM_MODEL_PROVIDER`, `HIGH_MODEL_PROVIDER` | Override the provider per effort tier. Blank values inherit `MODEL_PROVIDER`. `jetstream2` is also accepted as an alias for `jetstream`. |
| `OLLAMA_BASE_URL`, `OLLAMA_DOCKER_BASE_URL` | Ollama's OpenAI-compatible chat endpoint: `http://localhost:11434/v1` on the host, `http://host.docker.internal:11434/v1` in Compose. Local Ollama needs no real API key. |
| `LOW_MODEL`, `MEDIUM_MODEL`, `HIGH_MODEL` | Model IDs available from the selected provider. The visualization workflow uses the medium model and requires structured output support. |
| Provider credentials | For Jetstream, fill in `JETSTREAM_API`. For other providers, configure the credential expected by the provider integration in your shell, such as `OPENAI_API_KEY`. |
| `JETSTREAM_API`, `OPENAI_API`, `CLAUDE_API`, `GEMINI_API` | The settings loader requires all four fields to exist. Leave unused fields blank. |

Keep real credentials and connection strings in your local `.env` or shell environment.

To use local Ollama for every tier, run `ollama pull gpt-oss:20b`, set
`MODEL_PROVIDER=ollama`, leave the three provider overrides blank, and set `LOW_MODEL`, `MEDIUM_MODEL`, `HIGH_MODEL` to
`gpt-oss:20b`, then restart the Python process or run
`docker compose up -d --build api mcp`. The same workflow and model tiers are used.
Ollama must be running and reachable from Docker. Embedding and evaluation judge
settings remain separate from the agent provider.

For mixed local/cloud operation, use:

```dotenv
LOW_MODEL_PROVIDER=ollama
LOW_MODEL=gpt-oss:20b
MEDIUM_MODEL_PROVIDER=jetstream
MEDIUM_MODEL=gpt-oss-120b
HIGH_MODEL_PROVIDER=jetstream
HIGH_MODEL=gpt-oss-120b
ROUTER_EFFORT=low
EXPLORE_EFFORT=low
JETSTREAM_RPM=12
JETSTREAM_TPM=120000
LLM_MAX_OUTPUT_TOKENS=4096
LLM_MAX_RETRIES=3
```

Routing, conversation, and simple observation exploration then run locally;
analysis, visualization planning, and research use the configured cloud tiers.
Ollama must support tool calling and structured output for the selected model.
Restart host Python processes after editing `.env`. For Compose, run
`docker compose up -d --build api mcp`; containers use `OLLAMA_DOCKER_BASE_URL`.

Cloud calls are paced evenly by RPM and share a rolling 60-second TPM budget.
Each attempt reserves the UTF-8 byte length of the full request JSON plus the
maximum output tokens. This deliberately conservative estimate includes messages,
tool schemas, and structured-output schemas; it is not exact tokenizer usage.
Oversized reservations fail before sending rather than waiting forever. Reduce
context/output size or raise the configured TPM budget when that occurs.
`OPENAI_RPM`/`OPENAI_TPM` control direct OpenAI calls; `OLLAMA_RPM`/`OLLAMA_TPM`
default to zero (disabled). These budgets apply to OpenAI-compatible chat requests
from ModelFactory, not embeddings or external evaluation clients.

The SDK owns bounded retries (`LLM_MAX_RETRIES`, default 3); agent middleware
does not retry exhausted model calls. HTTP 429 responses produce a warning with
provider, error code/type, request ID, and Retry-After, without raw payloads.
Requests share a cooldown honoring Retry-After or exponential backoff with jitter
(`LLM_RETRY_INITIAL_SECONDS=2`, `LLM_RETRY_MAX_SECONDS=60`).
`LLM_MAX_QUEUE_SECONDS=180` bounds local admission waits per attempt. Interactive
CLI sessions remain open after exhausted HTTP 429 retries; one-shot CLI calls
exit with status 75. Other errors continue to raise normally.

Limits are shared across tiers and threads within one Python process. Separate
CLI sessions, API worker processes, and containers have independent budgets;
divide budgets between them if they share the same provider quota. The example
values are application pacing settings, not verified Jetstream account quotas.
Provider congestion can still cause 429 even with conservative local budgets.

## Run the agent

### LangSmith tracing

LangSmith captures the CLI and HTTP chat workflow, nested agents, model calls,
tool arguments/results, errors, latency, and model-reported token usage. Create
a LangSmith API key at https://smith.langchain.com and set these in local `.env`:

```dotenv
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=your-langsmith-api-key
LANGSMITH_ENDPOINT=https://api.smith.langchain.com
LANGSMITH_AGENT_ID=as-drought-agent
LANGSMITH_AGENT_ENVIRONMENT=local
```

For the agent-based quickstart, set `LANGSMITH_AGENT_ID=as-drought-agent`
and `LANGSMITH_AGENT_ENVIRONMENT=local`, using the registered agent ID from
your LangSmith setup. Agent addressing takes precedence over `LANGSMITH_PROJECT`;
the integration never passes both destinations to the SDK. Workspace ID is
optional unless required by your API key's scope. A 403 alone does not prove
that Workspace ID is missing. `ANTHROPIC_API_KEY` in the generic Deep Agents
quickstart selects its example model provider; this project's Ollama/Jetstream
models do not require an Anthropic key for tracing.
Remove `LANGSMITH_PROJECT`, `LANGCHAIN_PROJECT`, and `LANGCHAIN_SESSION` from
the agent runtime's `.env` and shell. For a project-based workspace instead,
unset `LANGSMITH_AGENT_ID` and set `LANGSMITH_PROJECT` to the desired project.
Every CLI/API turn carries both `thread_id` and `session_id` metadata, including
nested model and tool runs. The tracing setup follows the maintained
`langchain-agent-tracing` skill (the replacement for `langsmith-trace`).

Restart the CLI, or rebuild/recreate the API containers with
`docker compose up -d --build api mcp`. Run a chat request, then open the selected
project in LangSmith. CLI turns share the CLI session ID; HTTP turns share the
returned conversation ID through `session_id` metadata, so follow-ups can be
viewed together. Open the Explorer's `get_observations` tool run to inspect
the exact station, variable, dates, returned rows, and validation result.
The local `scripts/trace_chat.py` diagnostic runner uses the same integration.

Tracing defaults to disabled. `.env` settings are passed to the LangSmith client
explicitly, so shell exports are unnecessary. Leave credentials out of Git.
When enabled, prompts, tool arguments, observation results, and responses are
sent to your configured LangSmith destination. Set `LANGSMITH_HIDE_INPUTS=true`
and/or `LANGSMITH_HIDE_OUTPUTS=true` to omit those payloads. Set
`LANGSMITH_TRACING_SAMPLING_RATE` between 0 and 1 to reduce trace volume
(default 1). Set `LANGSMITH_WORKSPACE_ID` if your API key requires an explicit
workspace, and adjust `LANGSMITH_ENDPOINT` for regional/self-hosted deployments.
Tracing records existing model requests; it does not add inference calls.
No LangSmith key or project is created automatically.

For HTTP 401/403, confirm the API key has trace-write access to the selected
destination. Set `LANGSMITH_WORKSPACE_ID` only if the key's scope requires an
explicit workspace. Ensure
the endpoint matches your workspace region (US, EU, or APAC). Check access
without submitting any traces using `uv run python scripts/check_langsmith.py`.
A successful read check does not establish trace-write permissions. After an
authorization rejection, subsequent turns in the same process run without
tracing; fix the configuration and restart to resume uploads. Errors from an
already-buffered upload can still appear during the failing turn. Set
`LANGSMITH_TRACING=false` to disable tracing explicitly while troubleshooting.

Implementation follows the official LangSmith
[programmatic tracing guide](https://docs.langchain.com/langsmith/trace-without-env-vars)
and [LangGraph observability guide](https://docs.langchain.com/oss/python/langgraph/observability).

Frontend chatboxes can call `POST /api/v1/chat` on the existing FastAPI server.
Send `{"message":"your question"}` and reuse the returned `conversation_id` for
follow-ups. Responses include Markdown answers and Plotly figures. See the
[chat API examples and session behavior](src/api/README.md#agent-chat).
`docker compose up -d --build` starts the API and its internal MCP dependency after
database/RAG initialization; the default API URL is `http://127.0.0.1:8000`.
Compose also publishes that same MCP service at `http://localhost:8001/mcp` for
host-run chat and evaluation scripts. Do not start a separate Python MCP server
while Compose is running. `MCP_PORT` changes the localhost port; update the host
`MCP_SERVER_URL` to match. The API keeps using `http://mcp:8001/mcp` internally.
MCP readiness checks verify the required tool registry, including retrieval,
availability, observation samples and station comparisons, rather than just an
open port. Check it with `python -m ai_drought_agent.mcp_server.health`.

For development without the Compose MCP service, start the MCP server in one terminal:

```sh
uv run python -m ai_drought_agent.mcp_server.server
```

In a second terminal, start the routed chat. It streams progress, keeps follow-ups in the current session, and links to interactive HTML charts when available. The server runs at `http://localhost:8001/mcp`.

```sh
uv run python scripts/chat.py
```

Try these prompts for exploration, analysis, and visualization.

- Which weather stations are active?
- Assess drought at NSTU over the last 90 days and compare it with the area.
- Plot daily temperature at NSTU for the last 30 days.

Pass a question as an argument to test one turn, for example `uv run python scripts/chat.py "What variables are available?"`.

Requests such as "give me the rainfall in Aasu in Jan 2026" show recorded observations
through Explorer. Ask for "total rainfall" or "average" to calculate statistics;
ask to "plot" for a chart. A past date alone does not trigger historical-normal
comparisons or drought assessment. Those tools are enabled only when the request
calls for them. Observation previews disclose truncation and missing records.

The graph and agent entry points are unchanged. Within `ExploreAgent`, observation
requests now use a required validated selection, bounded read-only repository
query, evidence checks, and a directly rendered table. Common catalog station/
variable/calendar periods need no model call after routing; unfamiliar date
phrasing uses a compact structured planner, which can request clarification.
Catalog and availability questions retain the existing tool-calling path.
The last successful selection is stored for CLI and HTTP follow-ups, scoped to
each conversation. Missing station/variable/date fields do not silently default
to another station or period. Daily records use inclusive `local_date` bounds
and `interval_seconds=86400`; raw/all-cadence and hourly requests are explicit.
Explicit fields override the previous selection. Named months with relative
years ("January last year", "March through November this year", "February two
years ago") are resolved from the current American Samoa date before any
previous-selection year is inherited. Unresolved model plans request missing
fields; they cannot supply claims about database availability without a query.

Observation results distinguish `ok`, `empty`, `invalid_selection`,
`validation_failed`, and `query_failed`. Only a successful matching query may
produce an empty-data statement. Errors never imply missing measurements, and
zero/partial records preserve their values and quality flags. Previews are
limited to 100 rows (or a smaller `MAX_ROWS`) with explicit truncation notices.
The executable regression cases are in `tests/test_chat_observations.py`.

Coverage/date-bound/cadence tables also use a required query-backed path inside
`ExploreAgent`. Per-station coverage uses `detail=summary`, with each station's
own recorded dates, cadence, and row count; network-wide bounds are never copied
to individual stations. Global bounds and cadence requests retain their distinct
result shapes. Selected stations without records are reported separately, and
paginated summary results are collected before rendering. These checks apply
even when the router mislabels a coverage request as observations. Yearly
availability figures retain the existing visualization delegation path.

Run the offline scope checks with `uv run pytest tests/test_request_scope.py`.
To check routing against your configured model endpoint, set
`$env:RUN_LIVE_AGENT_TESTS="1"` in PowerShell and run
`uv run pytest tests/test_router_agent.py`. These live checks make model requests.

### Generate a chart

With the MCP server running, run the visualization smoke script with your own question:

```sh
uv run python scripts/test_visualization_agent.py "Plot daily temperature at NSTU for the last 30 days."
```

Run it without a question to exercise both built-in examples, including a temperature–humidity scatter plot. The script writes Plotly figure JSON to standard output. Both examples require matching observations in the database.

## Run a question bank

Run the CSV questions through the agent and save answers, tool usage, LLM call counts, tokens, and configurable cost estimates:

```sh
uv run python scripts/run_system_tests.py --limit 3
uv run python scripts/run_system_tests.py --resume
```

Results are saved to `outputs/system-tests/system-test-results.csv`. Start the MCP server as described above. See the [batch runner instructions](docs/system-test-runner.md) for running all 200 questions, pricing, filters, logs, and context options.

## Tests

```sh
uv run pytest tests/test_analytics.py tests/test_visualization.py -q
```

These focused tests use fixtures or mocks in place of live services. Run `uv run pytest` with a configured PostgreSQL connection and model provider to include the integration checks.

## Repository layout

Start the dashboard frontend and backend together with `python run_dashboard.py` from the repository root. See the [dashboard instructions](dashboard/README.md) for dependencies and port options. Press Ctrl+C to stop both services.

The database-backed [dashboard FastAPI service](src/api/README.md) can also run separately with `uv run uvicorn api.main:app --app-dir src --host 127.0.0.1 --port 8000`. Its interactive endpoint documentation is at `/docs`.

For the local-document research implementation, follow the [RAG bootcamp (Days 15–19)](docs/rag-bootcamp.md), [implementation reference](docs/rag-implementation.md), and [complete source companion](docs/rag-solution-source.md). Setup, extraction dry runs, and ingestion use `scripts/rag.py`; online retrieval is disabled until configured.

| Path | Contents |
| --- | --- |
| [`src/ai_drought_agent/app/`](src/ai_drought_agent/app/) | Agent workflows, settings, database access, and analysis and visualization services |
| [`src/ai_drought_agent/mcp_server/`](src/ai_drought_agent/mcp_server/) | MCP server and environmental data tools |
| [`scripts/`](scripts/) | Chat clients and visualization examples |
| [`tests/`](tests/) | Analytics, visualization, database, and model checks |

## License

The project's original source code is licensed under the [MIT License](LICENSE).
Third-party dependencies, datasets, and referenced publications retain their own
licenses and terms.

## Availability visualization

Numeric AI Analyst reports include supporting figures by default, even without an explicit chart
request. Figures use the existing verified tables; no extra observation query is needed just for
plotting. A missing or invalid chart request falls back to the main numeric summary table.
When numeric evidence is unavailable, the report explains that limitation instead of inventing a chart.
Narrative review checks that explanations describe the magnitude and meaning of a finding, account
for coverage and partial readings, and distinguish recorded differences from causes or statistical
significance. Two-row comparison arithmetic is supplied deterministically to the existing review call.

Chat supports yearly record-count heatmaps, bar charts, and line charts across catalog stations.
For example: `Draw a heatmap of available rainfall data by year for all stations`.
Both the Explorer and Visualization graph routes handle this selection directly from catalog and
paginated yearly availability evidence. No single-station planning or generated chart code is
needed. Years between the first and last records remain visible, including zero-count years;
selected stations without records remain visible too. Variables and sampling intervals are separate
series. Counts include partial readings and do not represent rainfall amounts or completeness
percentages. Existing configured station exclusions still apply to the agent catalog.

The Explorer builds yearly charts from one complete aggregate database snapshot, rather than
repeating the aggregation for every 100-row transport page. Charts allow up to 20,000 selected
station/variable/cadence/year rows; the 1,000-row Markdown table limit does not apply to charts.
The MCP tool retains its paginated response contract for external callers.

An explicit range such as `from 2017 to 2026` filters the yearly chart inclusively. Relative-year
and month-level coverage filters currently require clarification rather than being silently ignored.
Measurement charts retain their single-station workflow and allow at most 366 days.


## Visualization metrics and request coverage

Yearly availability supports recorded-row counts and explicitly requested
available/missing-day percentages. Weather/stream category, station status,
calendar window and chart type are preserved. Percentage evidence counts distinct
recorded local days, with leap-year and current-year handling; it is not inferred
from raw row counts. Measurement requests preserve line, area, bar, histogram,
box and scatter styles. See [visualization behavior](docs/visualization-behavior.md)
for the exact metric definition, scope and supported requests.
