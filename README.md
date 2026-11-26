# American Samoa Drought Agent

A Python agent for exploring environmental monitoring data from American Samoa. Ask questions about stations, variables, or observations in plain language, or request a daily time series or a chart comparing two variables at one station. The agent uses observations from PostgreSQL and returns charts as Plotly JSON for rendering in a client.

## What you can do

- Discover weather stations and other station categories, resolve station codes, and list available variables and units.
- Retrieve observations by station, variable, and date range. The MCP server also provides latest readings, summaries, station comparisons, and extrema.
- Ask for a daily chart, such as temperature over time or the relationship between temperature and humidity. The visualization agent groups readings by the station's local date and pairs two variables on days with observations for both.

## How it works

The LangGraph chat workflow routes requests to conversation, data exploration, analysis, or visualization and keeps in-memory conversation history. The FastMCP server provides tools to query PostgreSQL through SQLAlchemy and generate charts.

The visualization agent uses MCP to look up stations and variables, retrieve observations, and send prepared rows to the visualization service. The service uses pandas and Plotly to build the figure and returns serialized JSON.

## Set up locally

You need Python 3.14, [uv](https://docs.astral.sh/uv/), a populated PostgreSQL database, and a supported model provider. To create a local TimescaleDB database and import the supplied historical CSVs, follow the [database setup and gap-download instructions](docs/database-ingestion.md). The ingestion scripts use the application's existing [table definitions](src/ai_drought_agent/app/database/models.py).

With Docker running, set `db_password`, `HCDP_API`, and `PGADMIN_DEFAULT_PASSWORD`
in `.env`, then start the database, pgAdmin and data initialization from the root:

```sh
docker compose up -d --build
docker compose logs -f ingest gap-fill
```

PostgreSQL and [pgAdmin](http://localhost:5050) remain live after the import and gap
jobs finish. Run `docker compose ps -a` to inspect health and job exit statuses.
pgAdmin uses `PGADMIN_DEFAULT_EMAIL` / `PGADMIN_DEFAULT_PASSWORD` for its web login;
the saved **Drought Database** connection uses your `db_user` / `db_password`.

From the repository root, install the locked dependencies and copy the environment template:

```powershell
uv sync --locked
Copy-Item .env.example .env
```

On macOS or Linux, use `cp .env.example .env` for the second command. Edit `.env` with these values:

| Setting | Value |
| --- | --- |
| `DATABASE_URL` or `db_*` | Supply a PostgreSQL URL, or leave it blank and set `db_name`, `db_user`, `db_password`, `db_host`, and `db_port`. The application and ingestion scripts share these settings. |
| `MODEL_PROVIDER` | Use `jetstream` for the Jetstream endpoint or a LangChain provider identifier such as `openai`. |
| `LOW_MODEL`, `MEDIUM_MODEL`, `HIGH_MODEL` | Model IDs available from the selected provider. The visualization workflow uses the medium model and requires structured output support. |
| Provider credentials | For Jetstream, fill in `JETSTREAM_API`. For other providers, configure the credential expected by the provider integration in your shell, such as `OPENAI_API_KEY`. |
| `JETSTREAM_API`, `OPENAI_API`, `CLAUDE_API`, `GEMINI_API` | The settings loader requires all four fields to exist. Leave unused fields blank. |

Keep real credentials and connection strings in your local `.env` or shell environment.

## Run the agent

Start the MCP server in one terminal:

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

## Tests

```sh
uv run pytest tests/test_analytics.py tests/test_visualization.py -q
```

These focused tests use fixtures or mocks in place of live services. Run `uv run pytest` with a configured PostgreSQL connection and model provider to include the integration checks.

## Repository layout

For the local-document research implementation, follow the [RAG bootcamp (Days 15–19)](docs/rag-bootcamp.md), [implementation reference](docs/rag-implementation.md), and [complete source companion](docs/rag-solution-source.md). Setup, extraction dry runs, and ingestion use `scripts/rag.py`; online retrieval is disabled until configured.

| Path | Contents |
| --- | --- |
| [`src/ai_drought_agent/app/`](src/ai_drought_agent/app/) | Agent workflows, settings, database access, and analysis and visualization services |
| [`src/ai_drought_agent/mcp_server/`](src/ai_drought_agent/mcp_server/) | MCP server and environmental data tools |
| [`scripts/`](scripts/) | Chat clients and visualization examples |
| [`tests/`](tests/) | Analytics, visualization, database, and model checks |
