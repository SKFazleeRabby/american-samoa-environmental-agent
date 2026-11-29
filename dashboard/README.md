# Drought Decision Dashboard

React + Vite dashboard connected to the database-backed FastAPI service in `src/api`. All displayed observations, units, SPI results, historical comparisons, station metadata, alerts, and timestamps come from the API. There is no mock-data fallback.

The dashboard accepts arbitrary observation date ranges. Drought indicators use
the last eligible Tuesday inside the selected range. SPI-3/6/12
share a completed-Monday cutoff, with a matched percentile for each lookback;
the historical chart uses the SPI-3 window. See
[weekly assessment dates and limitations](../docs/weekly-drought-assessments.md).

## UI guidance

Follow the professor's direction in [AGENTS.md](AGENTS.md) for every UI change: sparse, practical screens for weather and hydrology staff. Data, dates, units, coverage, and working downloads take priority. Use restrained colors and plain controls; avoid decorative cards, promotional copy, gradients, heavy shadows, or animated effects.

Explorer results open to **Data**. **Chart** is a secondary view; station statistics and methods are available in an expandable section. The weekly variable inventory is a table, and selecting a variable queries its records directly. Shared styling for Dashboard, Data Explorer, and AI Analyst is in `workspace.css`.

## Start both services

For a production build of the whole application, run from the repository root:

```sh
docker compose up -d --build
```

Open **http://localhost:8080**. Docker builds the frontend with the pinned pnpm
version and frozen lockfile, then serves the static output with Nginx. The frontend
waits for API health; `/api/` is proxied to `api:8000` on the Compose network,
including Explorer queries, CSV exports and the chat endpoint. API paths keep their
original status codes and never fall back to the SPA HTML. Long-running agent
requests have a five-minute proxy read timeout. Hashed assets are cached; the app
HTML is revalidated. Local dependency folders and environment files are excluded
from the image; no server credentials are sent to the browser.

Set `FRONTEND_PORT` in the root `.env` to change port 8080. The default bind address
is `0.0.0.0` for access via your server's address; set
`FRONTEND_BIND_ADDRESS=127.0.0.1` for local access only. Host development below
continues to use Vite on port 5173.

From the repository root, start both services in one terminal:

```powershell
python run_dashboard.py
```

`uv run python run_dashboard.py` also works. Node.js must be available: the launcher checks PATH, a portable runtime in `.tools/node/`, and standard Windows installation locations. You can specify another installation with `--node "C:/path/to/node.exe"` or the `NODE_BINARY` environment variable. It adds the selected Node directory to the frontend process's PATH. After installing Node.js LTS globally, reopen PowerShell so its PATH refreshes.

The launcher uses the project's `.venv` when available, labels each service's logs, and waits for both HTTP servers to start. Open http://127.0.0.1:5173/ (API docs: http://127.0.0.1:8000/docs). Press Ctrl+C to stop both services. If either service exits or fails to start, the launcher stops the other service too. Backend reload and Vite hot reload are enabled by default.

Install dependencies once with `uv sync --locked` in the root and `pnpm install` in `dashboard/`. Keep the root `.env` configured for your database. Startup checks server availability; database readiness remains available at the backend's `/ready` endpoint.

Optional ports and backend reload control:

```powershell
python run_dashboard.py --api-port 8010 --frontend-port 5174 --no-reload
```

The frontend proxy automatically follows `--api-port`. Occupied ports produce an error without stopping existing servers.

To run services separately, use two terminals:

Backend (uses the root `.env` and its existing `DATABASE_URL`):

```powershell
uv run --locked uvicorn api.main:app --app-dir src --host 127.0.0.1 --port 8000 --reload
```

Frontend, with already installed dependencies:

```powershell
node dashboard/node_modules/vite/bin/vite.js dashboard --host 127.0.0.1
```

Alternatively, with pnpm installed:

```powershell
cd dashboard
pnpm install
pnpm dev
```

Open the URL printed by Vite, usually http://127.0.0.1:5173/. FastAPI documentation is at http://127.0.0.1:8000/docs.

## Data Explorer

Open `#explorer` using the header's **Data Explorer** button. The React implementation follows `data-explorer-prototype.html`: a current-week inventory, monitoring map and registry, exploration history, and a floating natural-language composer. It uses live database observations; the prototype's synthetic measurements and responses are not included.

- The complete variable catalog appears automatically. The current week uses Monday through the last completed local day in `Pacific/Pago_Pago`; Monday morning can have zero completed current-week days. Unsupported station-variable pairs are excluded from coverage denominators. Active stations appear on the map by default; **Include inactive** adds historical stations to the map and registry.
- Ask, for example, `Compare rainfall at Aasu and Afono over the last 30 days`, `Show average temperature this week`, or `Show the relationship between temperature and humidity`. Common requests resolve against the catalog; other wording uses the backend's existing LangChain `ModelFactory` and structured selection output. Provider credentials remain on the backend. Unsupported or ambiguous requests surface an error or clarification.
- Each successful response retains its canonical station/variable/date scope. Follow-ups inherit that scope, while newly selected or explicitly mentioned stations can change it. History remains in memory across workspace view switches and clears on page reload. Canceling prevents a stale response from updating the UI; an in-progress server database query can continue until its bounded timeout.
- Responses contain a summary, station summary table, detailed methodology, interactive line/bar/comparison charts (scatter for paired-variable queries), and a paginated detailed table. Chart legend visibility is independent of table/export scope. Missing daily values are never filled with zero.
- Result exports use the successful query scope and include **every matching row**. The independent **Download data** drawer selects stations, variables, dates, daily/weekly/monthly resolution, and CSV without a conversation. Its debounced server preview reports row counts and missing/partial periods. Downloads remain disabled while the selection is invalid or its preview is outdated.
- Limits: 50 stations, 10 variables, 366 inclusive days, and 50,000 expected supported daily records per request. Larger requests require smaller selections; no silent truncation. SPI/drought assessment and research are separate agent workflows; the explorer does not claim to perform them.

Endpoints and numerical semantics are documented in `src/api/README.md`. The map uses attributed geoBoundaries geometry and stored station coordinates. Restart an older FastAPI process after adding these routes; an old server can continue returning 404 even while Vite hot reloads the updated UI.

## Dashboard and AI Analyst workspace

The header switches between the existing Dashboard and AI Analyst (`#dashboard` / `#analyst`), with browser Back/Forward support. Dashboard filters and the current conversation remain mounted when switching views.

AI Analyst provides a responsive conversation sidebar, history search, new/rename/delete controls, saved drafts, suggested prompts, message copy and reuse, and Markdown conversation export. Enter sends; Shift+Enter inserts a line break. History, drafts, server conversation IDs, assistant replies and figures are saved in browser local storage. Storage failures are shown in the interface.

Sending invokes `POST /api/v1/chat`, which runs the existing routed agent. Follow-ups reuse the returned server conversation ID. Answers render Markdown, source links, tables and interactive Plotly figures; the Plotly bundle loads only when a reply contains a figure. Raw HTML and Markdown images are not rendered. The interface shows a waiting state while the complete answer is generated; it does not simulate streaming.

Concurrent sends in the same conversation are disabled. Replies stay with their originating conversation even if the user switches chats while waiting. Failed requests display their real error and a retry control; expired server sessions require a new conversation and leave saved messages visible. API restarts clear server context, while local history remains on the device. Deleting an idle conversation also forgets its server session; deleting a busy conversation is disabled. File uploads are explicitly disabled because the API accepts text only. No files are uploaded or analyzed.

Explorer support discovery now reads transactionally maintained station/variable metadata, including pairs with only missing or invalid records. Its latest-reading lookup uses the same small usable-observation read table as the dashboard. Neither operation plans across all historical Timescale chunks on each request. Date-window records, pagination and CSV retain the same scope and missing-data rules.

## Connection configuration

Development and Vite preview proxy `/api` to `http://127.0.0.1:8000` by default. No frontend credentials or CORS changes are needed for the default proxy.

For a different backend, copy `dashboard/.env.example` to `dashboard/.env.local` and configure:

```dotenv
DASHBOARD_API_PROXY_TARGET=http://127.0.0.1:8000
VITE_API_BASE_URL=
```

Restart Vite after changing connection settings. `DASHBOARD_API_PROXY_TARGET` is used only by Vite's server. `VITE_API_BASE_URL` is public browser configuration: leave it blank for same-origin requests, or set a public API origin before a separately hosted frontend is built. Direct requests to another origin require that frontend origin in the backend's `API_CORS_ORIGINS`.

For production, serve `/api` through the same-origin reverse proxy to FastAPI, or build with an explicit public `VITE_API_BASE_URL`. Vite's development proxy is not a deployed production API server. Database passwords and provider keys must remain in the backend configuration, never in a `VITE_` variable.

## Data behavior

Current-condition cards load independently from the historical dashboard report.
The SPI and historical panels continue to show loading state until the complete
report arrives. Filter changes cancel obsolete requests for both stages. The
server may cache observation inputs for up to 60 seconds by default; set
`DASHBOARD_CACHE_SECONDS=0` on the API to disable that cache. Latest-observation
timestamps use the database's transactionally maintained read table.

- Initial dates cover the last ten completed days in `Pacific/Pago_Pago`. Reporting periods never silently move to an older, better-covered window.
- Default station selection uses the backend's active rainfall network. Explicit selections send canonical station codes, not display names. Reset restores the default network and current completed ten-day window.
- Date, station, refresh, and reset controls request a new combined report. Rapid changes are coalesced; obsolete requests are aborted and cannot overwrite the current selection. Old report values are cleared while the new selection loads.
- Cards use stored units. Soil moisture is not labeled mm unless the database unit says so. Temperature uses the backend's mapping from the real `air_temp` variable.
- Null observations remain unavailable. Line charts break at gaps, cumulative plots stop after a missing day, and incomplete station totals are not plotted as zero. Measured zero is still shown as zero.
- SPI cards display the actual status and baseline-window coverage, including insufficient history. SPI-based USDM equivalents are not official designations.
- Weekly blocks use observed seven-day totals and the backend reference threshold. Missing weeks are labeled as gaps, not forecasts.
- Map points use database latitude/longitude. No island outline, invented station positions, or assumed island membership is used. Gray markers mean SPI classification is unavailable.
- Station priorities and insights come from backend comparisons and rules. Relative rankings are not presented as official warnings.
- Latest times are observed measurement timestamps in American Samoa time, not ingestion or refresh timestamps. They can lie outside the selected reporting window.
- Export downloads the real backend CSV for the successful report's exact dates and station list. The button stays disabled while a new report loads.
- Connection and validation errors remain visible with Retry/Refresh controls. A failed request never restores the design prototype's sample values.

When the active network has incomplete coverage, an area total can be unavailable even though some station totals exist. Select a verified station group to inspect local coverage; the dashboard preserves that difference.

## Build and check

```powershell
cd dashboard
pnpm test
pnpm build
pnpm preview
```

Without a package-manager command, after dependencies are installed:

```powershell
node --test tests/*.test.js
node node_modules/vite/bin/vite.js build
```

The Node tests cover timezone dates, actual-zero versus missing values, chart gaps, coordinate validity, station-code encoding, API errors, request cancellation/timeouts, response validation, and real CSV requests. Browser checks cover the live proxy, station/date controls, and responsive layout. Backend tests remain in `tests/test_dashboard_api.py`.

## Files

| File | Responsibility |
| --- | --- |
| `src/App.jsx` | Layout, filter state, data presentation, export interaction |
| `src/useDashboard.js` | Request lifecycle, cancellation, loading/error state |
| `src/api.js` | Configurable HTTP client, response/error handling, CSV requests |
| `src/data.js` | Presentation helpers, Samoa dates, gap-aware chart geometry |
| `src/charts.jsx` | SVG charts and coordinate-based station display |
| `src/Icons.jsx` | Local icon symbols |
| `vite.config.js` | Development/preview API proxy |
| `styles.css` | Responsive visual design |
