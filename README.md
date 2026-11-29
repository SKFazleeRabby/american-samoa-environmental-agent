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
| `MODEL_PROVIDER` | Use `jetstream`, `ollama` for local chat, or a LangChain provider identifier such as `openai`. |
| `OLLAMA_BASE_URL`, `OLLAMA_DOCKER_BASE_URL` | Ollama's OpenAI-compatible chat endpoint: `http://localhost:11434/v1` on the host, `http://host.docker.internal:11434/v1` in Compose. Local Ollama needs no real API key. |
| `LOW_MODEL`, `MEDIUM_MODEL`, `HIGH_MODEL` | Model IDs available from the selected provider. The visualization workflow uses the medium model and requires structured output support. |
| Provider credentials | For Jetstream, fill in `JETSTREAM_API`. For other providers, configure the credential expected by the provider integration in your shell, such as `OPENAI_API_KEY`. |
| `JETSTREAM_API`, `OPENAI_API`, `CLAUDE_API`, `GEMINI_API` | The settings loader requires all four fields to exist. Leave unused fields blank. |

Keep real credentials and connection strings in your local `.env` or shell environment.

To use local Ollama for the agent, run `ollama pull gpt-oss:20b`, set
`MODEL_PROVIDER=ollama` and `LOW_MODEL`, `MEDIUM_MODEL`, `HIGH_MODEL` to
`gpt-oss:20b`, then restart the Python process or run
`docker compose up -d --build api mcp`. The same workflow and model tiers are used.
Ollama must be running and reachable from Docker. Embedding and evaluation judge
settings remain separate from the agent provider.

## Run the agent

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
