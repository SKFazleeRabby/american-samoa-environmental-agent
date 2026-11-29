# Dashboard and agent HTTP API

FastAPI endpoints backed by the project's SQLAlchemy repositories, services and routed AI agent. The React dashboard and Data Explorer use the Vite proxy. Dashboard calculations require no model calls; Explorer planning and chat use the existing model configuration. All observations, units, station status, and coverage come from the database. No mock observations are used.

## Agent chat

`POST /api/v1/chat` sends a message through the same routed agent as the terminal
chat, including conversation, exploration, analysis, RAG research and visualization.
The endpoint returns one complete JSON answer; it does not stream tokens.

Start a new conversation by omitting `conversation_id`:

```json
{"message": "What does the WRRC ASPA handbook say about rain gauge maintenance?"}
```

Example response shape (content is illustrative):

```json
{
  "conversation_id": "3952d0fa-76c0-4cd8-91b5-e8d66755969d",
  "answer": {
    "content": "The handbook describes inspection and cleaning. [Source, PDF p. 16](https://example.org/handbook.pdf)",
    "visualizations": []
  },
  "route": "research"
}
```

Send the returned ID with follow-ups. Each visualization contains a `title` and
Plotly `figure` with `data` and `layout`. Citation links are included in the answer's
Markdown. Internal prompts, tool results and model credentials are not returned.

```javascript
// Keep this value per chatbox/conversation, not in one global shared user session.
let conversationId = null;

async function sendMessage(message) {
  const response = await fetch('/api/v1/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, conversation_id: conversationId }),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.detail || 'Chat request failed');
  conversationId = result.conversation_id;
  return result.answer; // Render .content as Markdown; render .visualizations as Plotly.
}

async function newChat() {
  if (conversationId) {
    const response = await fetch(`/api/v1/chat/${conversationId}`, { method: 'DELETE' });
    if (!response.ok && response.status !== 404) throw new Error('Could not clear chat');
  }
  conversationId = null;
}
```

The relative URL works through the existing Vite `/api` proxy. Other frontends can
use `http://127.0.0.1:8000/api/v1/chat` and configure `API_CORS_ORIGINS` for their origin.
Disable sending while a turn is pending. Agent requests can take longer than
dashboard requests, so configure your frontend/reverse-proxy timeout accordingly.

The bundled AI Analyst UI implements this flow, including server session IDs,
saved Markdown replies, citation links, lazy-loaded Plotly charts, retryable
errors and explicit expired-session handling. Uploads are disabled; chat accepts
text only. The Vite chat proxy and production Nginx proxy allow long-running agent
requests, while the chat client stops waiting after four minutes.

| Status | Meaning |
| --- | --- |
| 200 | Complete answer with conversation ID |
| 204 | Conversation deleted (`DELETE /api/v1/chat/{conversation_id}`) |
| 404 | Unknown/expired conversation; start a new conversation without an ID |
| 409 | Concurrent turn or turn limit; wait for the pending turn or start a new chat |
| 429 | AI model service is busy/rate limited; respect the bounded `Retry-After` seconds header |
| 422 | Empty/over-4,000-character message, invalid UUID, or unsupported request fields |
| 503 | Agent/provider unavailable or conversation capacity reached |

Model rate limits are reported distinctly from a general agent outage. The
response detail contains safe retry guidance, never provider response bodies or
credentials. Exhausted Explorer model retries propagate as errors rather than
being stored as successful assistant replies. Failed turns leave the last
successful conversation history intact. Batch evaluation shares the configured
model service and should not be run concurrently with interactive chat when
the provider is returning capacity errors.

The November 28 incident was confirmed in API logs as `OpenAIRateLimitError`
from Jetstream. After stopping batch evaluation and deploying the error-handling
fix, a live AI Analyst request for active weather stations returned the six
eligible station codes from the database in 10.91 seconds. The model remains
`gpt-oss-120b`; this successful check does not guarantee upstream capacity.

History is isolated per server-generated conversation ID and stored in memory in
one API process. Defaults: 128 conversations, one-hour idle expiry and 50 successful
turns per conversation (`API_CHAT_MAX_SESSIONS`, `API_CHAT_SESSION_TTL_SECONDS`,
`API_CHAT_MAX_TURNS`). Failed turns do not enter history. Restarting the API clears
history. Run one worker as in Compose; multiple workers/replicas require a shared
session store. This endpoint uses the API's existing access model; conversation
IDs identify sessions rather than authenticated users.

For production startup, run `docker compose up -d --build`. Compose creates the
database/RAG schema, imports observations, initializes RAG, starts the internal MCP
server, then starts the API on `API_PORT` (default 8000). The API waits for MCP health.
Model credentials stay in server-side `.env`/environment configuration. MCP has no
published host port. Your embedding service and reference corpus must be available
as configured in the main README.

For host development, start the MCP server separately for analysis and charts:

```powershell
uv run --locked python -m ai_drought_agent.mcp_server.server
```

`MCP_SERVER_URL` defaults to `http://localhost:8001/mcp`; Compose sets it to
`http://mcp:8001/mcp`. The API launch command below serves chat and dashboard routes.

## Data Explorer

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/v1/explorer/overview` | All-variable inventory for the current local week, complete station catalog, active station coverage, measurement freshness |
| POST | `/api/v1/explorer/query` | Natural-language question plus optional previous scope and newly selected station; structured report, chart points, and first records page |
| POST | `/api/v1/explorer/records` | Paginated records for an exact selection; `page` and `page_size` (1–100) |
| POST | `/api/v1/explorer/export/preview` | Exact export row counts, missing rows, and partial aggregated periods |
| POST | `/api/v1/explorer/export.csv` | Complete CSV for the selection, independent of table pagination |

Selection bodies contain `start_date`, `end_date`, `station_codes`, `variable_codes`, and `resolution` (`daily`, `weekly`, `monthly`). Query requests contain `question`, optional `context` (the previous returned scope), and optional `selected_station`. Returned scopes additionally carry `chart_type` and `statistic`; omit these two presentation/analysis fields when submitting a selection to records or exports. Codes resolve case-insensitively to the catalog and must be unique.

`ExplorerPlanner` handles common catalog/date requests without a model and uses the existing `ModelFactory.with_structured_output` for other phrasing. The model plans a validated selection or requests clarification; it never generates SQL or observation values. Follow-ups inherit the previous successful scope. The browser sends only newly selected map context once, so an older map selection cannot overwrite a later explicitly named station. All-stations defaults use active stations; independent exports can explicitly include inactive historical stations.

Limits are 50 stations, 10 variables, 366 inclusive completed local days, and 50,000 expected supported daily records per selection. Exceeding a limit is a validation error, with no truncation. At most 2,000 characters per question. SPI, drought classification, historical percentiles, and research are separate agent workflows and are explicitly rejected by this observations endpoint.

Numerical behavior:

- Supported pairs come from configured active sources or stored observations. Unsupported station-variable pairs do not enter coverage denominators. Every supported station-day is represented; absent, invalid, conflicting, or unusable observations remain null.
- Precipitation and other accumulation variables require a stored 86,400-second daily total. Fine-cadence partial accumulations are not summed into invented daily rainfall. Conflicting stored daily values leave a conflict gap.
- Other variables prefer stored daily summaries; otherwise they use the finest stored cadence's mean/min/max, based on variable aggregation metadata. A usable daily sensor statistic does not certify complete intraday sampling. Units always come from the variable catalog.
- The overview's sum is a sum of observed supported station-days, explicitly documented as a network aggregate rather than island-average rainfall. Incomplete coverage remains visible. Query summaries separate station statistics. An explicitly requested average uses a mean; otherwise metadata defines the statistic. Extreme-station comparisons in summaries use complete station-day coverage only.
- Weekly buckets start Monday; monthly buckets start on the first. Aggregates are clipped to the requested range. Missing-only periods remain null; partial periods include `observed_days`, `expected_days`, and `status=partial`. Period bounds in the CSV reflect the actual selected interval.
- Query exports contain all requested daily variables and all pages. Chart-legend visibility never changes export scope. CSV includes dates, canonical codes, names, values, units, aggregation, status, and coverage; catalog strings are escaped against spreadsheet formula interpretation.

The implementation follows repository/service/router layering: `ExplorerRepository` reads bounded inputs; `ExplorerService` computes records, coverage, statistics and exports; `ExplorerPlanner` resolves questions; `api/explorer_schemas.py` and `api/routers/explorer.py` define HTTP contracts. Database mutations, public model credentials, and arbitrary SQL are not exposed.

## Run

From the repository root, with the existing database settings in `.env`:

```powershell
uv sync --locked
uv run --locked uvicorn api.main:app --app-dir src --host 127.0.0.1 --port 8000 --reload
```

- API documentation: [Swagger UI](http://127.0.0.1:8000/docs)
- Alternative documentation: [ReDoc](http://127.0.0.1:8000/redoc)
- Schema: [OpenAPI JSON](http://127.0.0.1:8000/openapi.json)

`DATABASE_URL` uses the same observation database as the agents. Keep credentials on the server. Existing settings are loaded by the project's settings class; unused model credential fields can remain blank as in `.env.example`. Chat models initialize lazily on chat requests; dashboard requests do not initialize chat or call embeddings.

The package build includes both `api` and `ai_drought_agent`. There is no separate frontend-to-database connection.

## Endpoints

| Method and path | Dashboard use |
| --- | --- |
| `GET /health` | Process liveness; does not query the database |
| `GET /ready` | Database connectivity; bounded connection check, HTTP 503 when unavailable |
| `GET /api/v1/stations` | Map coordinates, station names, category, timezone, operational status |
| `GET /api/v1/variables` | Available variable codes, units, descriptions, aggregation metadata |
| `GET /api/v1/dashboard` | All panels in one response, with a shared request-scoped rainfall input |
| `GET /api/v1/dashboard/current` | Current-condition cards without historical baseline/SPI work; used for progressive loading |
| `GET /api/v1/dashboard/overview` | Rainfall, SPI-3 equivalent category, sensor summaries, active-station count |
| `GET /api/v1/dashboard/rainfall` | Area daily rainfall, historical daily mean, previous period, cumulative trend |
| `GET /api/v1/dashboard/drought` | Area-first SPI-3/6/12, dry spell, historical comparison, station assessments and extremes |
| `GET /api/v1/dashboard/historical-rainfall` | Matched baseline windows, totals by year, percent of normal, percentile |
| `GET /api/v1/dashboard/weekly-rainfall` | Trailing seven-day totals and comparison with a selected reference threshold |
| `GET /api/v1/dashboard/stations` | Station totals, missing-day counts, dry runs, and priority station codes |
| `GET /api/v1/dashboard/alerts` | Data-gap notices and evidence-based relative station priorities |
| `GET /api/v1/dashboard/data-status` | Latest usable observation timestamps by station and variable |
| `GET /api/v1/dashboard/stations.csv` | CSV export of the same station rainfall comparison |

All JSON responses have typed Pydantic contracts in `schemas.py`. Interactive OpenAPI includes their full fields and validation constraints. Station-catalog filters accept `category=weather|stream|all` and `status=active|inactive|all`; catalog defaults are all categories and active stations.

## Common dashboard parameters

| Parameter | Default and meaning |
| --- | --- |
| `days` | 10, bounded 1–366; used if an explicit start date is absent |
| `start_date` | Inclusive local date (`YYYY-MM-DD`); requires `end_date` |
| `end_date` | Inclusive local date; defaults to yesterday in `Pacific/Pago_Pago` |
| `station_codes` | Repeat this query parameter for multiple canonical database codes; case-insensitive, maximum 50 |
| `ending_month` | `YYYY-MM` for SPI; defaults to the last complete calendar month through `end_date` |
| `threshold_mm` | Dry day means rainfall strictly below this positive value; default 1 mm |
| `weeks` | Weekly and combined endpoints only; 1–52, default 8 |
| `weekly_reference_mm` | Weekly and combined endpoints only; nonnegative reference, default 25 mm |

Dates must end before the current American Samoa local day. Explicit ranges contain at most 366 inclusive days. An SPI ending month cannot extend beyond the reporting end date. A future date, reversed range, invalid month, NaN/Infinity threshold, or inactive analytical station produces HTTP 422; an unknown station code produces HTTP 404.

Get actual station codes from the catalog first. For example:

```powershell
Invoke-RestMethod 'http://127.0.0.1:8000/api/v1/stations'
Invoke-RestMethod 'http://127.0.0.1:8000/api/v1/dashboard?days=30'
Invoke-RestMethod 'http://127.0.0.1:8000/api/v1/dashboard/rainfall?start_date=2025-09-01&end_date=2025-09-30'
```

Station selection follows this URL pattern, substituting real codes:

```text
/api/v1/dashboard?days=30&station_codes=FIRST_CODE&station_codes=SECOND_CODE
```

The date window is not automatically moved back to the latest available observation. If the chosen period lacks data, the response exposes those gaps.

## Scientific and coverage rules

1. **Active stations only for indicators.** Default analytical selection is active stations with stored daily rainfall. An explicit active station without rainfall is retained as missing, rather than silently excluded. Inactive records remain discoverable through the catalog but cannot enter drought calculations or baselines.
2. **No inferred island boundary.** The station table does not store island membership. Default scope is `active_station_network`; explicitly supplied codes give `selected_stations`. Use a verified station list for an island-specific assessment. Coordinates and station names are returned for map rendering and area identification.
3. **Equal station weights for rainfall.** A day is usable for the area only if every selected station has a usable daily total. One missing station leaves an area gap. Station records use their recorded local date and daily cadence; subdaily rainfall is not added on top of daily totals. Supported rainfall units are normalized by the existing drought service to mm.
4. **Missing is not zero.** Incomplete-period rainfall totals are null. Cumulative rainfall becomes null from the first gap onward. Individual complete daily points after that gap remain available. Station rankings exclude incomplete totals; longest-dry-run priorities require complete-period coverage. Dry-spell results with gaps remain confirmed lower bounds.
5. **Existing methodology.** SPI uses the existing two-parameter gamma/zero-adjustment implementation, 3/6/12-month windows, a fixed 1991–2020 reference, and 30 required complete historical SPI windows. The response supplies status and coverage when history is insufficient. SPI-based USDM categories are not official designations.
6. **Historical comparisons.** Full calendar-month ranges match calendar months; other ranges match the same ending calendar date and duration. Baseline chart windows are generated by the same service helper used for percent-of-normal and percentile. Each missing window is explicit. Daily normal lines are calendar-day means with their sample counts; they are distinct from complete-window totals.
7. **Sensor summaries and units.** Soil moisture, temperature, and humidity use their actual variable metadata units. Stored daily summaries are preferred; otherwise the mean at the finest stored cadence is used per station/day. Equal-weight means are computed over complete days among selected stations with usable data for that variable. Responses label reduced station/time coverage `partial` and include contributing/expected station and day counts. Soil moisture is not assumed to be mm, and temperatures are not assumed to be Celsius.
   Metric codes are stable frontend identifiers. `source_variable_code` identifies the actual database variable; for example, the existing `air_temp` variable supplies the `air_temperature` card.
8. **No invented forecast or official alert.** Weekly rows are observed trailing seven-day totals, not predictions. The configurable reference is a comparison line. Insights identify low percentiles, coverage gaps, and relative station extremes without claiming an official drought declaration.
9. **Timestamps mean observations.** Data status returns the latest usable measurement time, not a fabricated ingestion time or a promise that a source is up to date. It is not limited to the historical reporting window.

The combined endpoint shares inputs within each request. The API also maintains a
bounded, process-local input cache keyed by the exact station list, variable and
date range. `DASHBOARD_CACHE_SECONDS` defaults to 60 (0 disables it), and
`DASHBOARD_CACHE_MAX_ENTRIES` defaults to 16. Cache values are copied before reuse;
one request cannot mutate another request's inputs. Report metadata includes the
maximum input cache age. Full response objects and user filter selections are
not cached. Latest-observation metadata is read fresh.

### Dashboard query performance

Startup migration `003_dashboard_reads.sql` creates two ordinary PostgreSQL read
tables. `dashboard_daily_observations` retains each usable stored daily record,
including zero values and separate conflicting readings. Its series/date index
serves baseline history and eligible-station discovery without planning across
all Timescale chunks. `dashboard_latest_observations` holds the latest usable
timestamp/local date per station and variable. Units are joined from the current
variable catalog. Existing scientific validation still handles negative rain,
conflicting days, missing coverage, unit conversion and the 1991–2020 baseline.

Database triggers maintain both tables in the same transaction as observation
inserts, updates and deletes; truncation clears them. The one-time backfill briefly
blocks writers while readers remain available. Subsequent startup is idempotent.
Databases without this migration retain the original query path until setup runs.

Short-window sensor and Explorer queries include direct `observed_at` bounds in
addition to their authoritative `local_date` filters, allowing Timescale chunk
pruning. A conservative UTC envelope includes different UTC offsets and
end-stamped daily records. The frontend starts a separate `/dashboard/current`
request, allowing current-condition cards to appear while full historical panels
finish; CSV exports still use the completed full report scope.

Live verification on the same seven-station reporting window (2025-01-01 through
2025-01-10) measured 28.801 seconds before optimization, 0.256 seconds for the
first optimized response and 0.095 seconds for a repeat. `/dashboard/current`
returned in 0.006 seconds. The saved before/after reports matched after removing
generation timestamps and the new cache-age notice. These are local measurements,
not latency guarantees for every date range or deployment.

## Frontend use

Both Vite development origins are allowed by default. Set a JSON origin list in the server environment when needed:

```dotenv
API_CORS_ORIGINS=["http://localhost:5173","http://127.0.0.1:5173"]
```

For a future React data adapter:

```javascript
const query = new URLSearchParams({ days: '30' });
selectedStationCodes.forEach(code => query.append('station_codes', code));
const response = await fetch(`http://127.0.0.1:8000/api/v1/dashboard?${query}`);
if (!response.ok) throw new Error(`Dashboard request failed (${response.status})`);
const report = await response.json();
// report.overview.metrics, report.rainfall.points, report.drought.area,
// report.stations.stations, report.historical.windows, report.alerts.insights
```

Render missing values as unavailable and preserve chart gaps. The API does not convert missing data into the design prototype's mock values. It is a local read-only service with no frontend secrets; CORS is not an authentication mechanism.

## Tests

```powershell
uv run --locked pytest tests/test_dashboard_api.py tests/test_drought_agent.py -q
uv run --locked pytest tests/test_chat_api.py -q
```

API tests use actual SQLAlchemy queries against an isolated SQLite database, plus the real drought services. They cover gaps, equal weighting, invalid/inactive records, unit conversion, sensor cadence selection, history, SPI windows, selection, query bounds, CSV, CORS, safe database errors, and the complete response schema. They do not require the live observation database or model credentials beyond the existing settings template.

Implementation verification: 76 affected API/agent/drought/RAG/visualization tests passed; one opt-in RAG PostgreSQL test skipped. The wheel build includes the API package and its documentation. Read-only live checks returned HTTP 200 for health, readiness, OpenAPI, both catalogs, the combined dashboard, and a selected-station three-day report with complete rainfall coverage. The live check also verified the database's `air_temp` mapping. These checks performed no data writes.
