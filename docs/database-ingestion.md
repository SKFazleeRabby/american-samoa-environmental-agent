# Database setup, historical import, and API gap filling

The inputs are `database/sources/stations.csv`, `variables.csv`, and
`historical_data_combined.csv`. The scripts run independently of the LLM settings.
API initialization and gap downloading remain enabled; the application `ApiKey`
model and `api_keys` table have been removed from new database schemas. HCDP
credentials are read from the environment and are never stored in a table.
The supplied downloader was used as reference for HCDP authentication, UTC bounds,
rainfall aggregation, retries and response validation. This pipeline uses HCDP
Mesonet directly and supports the mapped weather variables, including temperature,
humidity and solar radiation as well as rainfall.

## Start and load with Docker

Install Docker Desktop with its Linux engine and Compose v2. From the repository
root, copy `.env.example` to `.env` if you do not already have one. Set:

```dotenv
db_name=drought
db_user=drought
db_password=choose-a-password
db_host=localhost
db_port=5432
HCDP_API=your-hcdp-bearer-token
PGADMIN_DEFAULT_EMAIL=admin@example.com
PGADMIN_DEFAULT_PASSWORD=choose-a-separate-admin-password
PGADMIN_PORT=5050
```

`db_uuser` is accepted if `db_user` is absent. Keep `.env` private. Quote values
containing dotenv/Compose special characters; single quotes preserve literal `$`.
Docker Compose uses the lowercase `db_*` keys above. Python scripts also accept
uppercase `DB_*` keys, with uppercase taking precedence.

```powershell
docker compose up -d --build
```

The root `compose.yaml` is the only deployment configuration:

Initial table creation also applies `003_dashboard_reads.sql`: an indexed daily
read table and a small latest-observation table, maintained transactionally by
database triggers. Existing observations are backfilled once while writes are
briefly blocked; repeat startup does not repeat the backfill. No source readings
are removed or modified. Run `python scripts/create_tables.py` with the normal
database configuration to apply this migration outside Compose.

`004_explorer_pairs.sql` additionally maintains a small count of observations per
station/variable pair for Explorer availability. Missing and invalid readings still
establish support, preserving the distinction between unsupported pairs and gaps.
This migration is also backfilled once and maintained on insert/update/delete and
truncate, so Explorer discovery does not scan every historical chunk per request.

| Service | Purpose | Lifecycle |
| --- | --- | --- |
| `db` | Upstream PostgreSQL 17 + TimescaleDB image | Stays running; persistent database volume |
| `ingest` | Create/migrate tables and import historical CSVs | Runs once after database health succeeds |
| `gap-fill` | Download and insert missing HCDP days | Runs once after a successful import |
| `rag-init` | Embed/index complete reference PDFs when `RAG_ENABLED=true` | Runs after a successful import; skips unchanged active documents |
| `mcp` | Agent data and visualization tools on the internal network | Starts after RAG initialization; health checked |
| `api` | Dashboard, explorer and AI chat HTTP endpoints | Starts after MCP health succeeds; host port `API_PORT` (8000 by default) |
| `frontend` | Production React build served by Nginx, with a same-origin API proxy | Starts after API health succeeds; web port `FRONTEND_PORT` (8080 by default) |
| `pgadmin` | Upstream pgAdmin 4 image, with the database registered | Stays running; persistent pgAdmin volume |

Only the Python jobs need custom images, `docker/ingestion.Dockerfile` and
`docker/rag.Dockerfile`. Database
and pgAdmin images are pulled directly; no database software is built or installed
with Python dependencies. Both jobs reuse the same worker image. Removed the
duplicate Compose file, Python Docker launcher, and redundant extension-init SQL.

At runtime, the database entrypoint creates the database/user from `POSTGRES_*`.
Compose waits for database health, then starts pgAdmin and the one-shot importer.
The importer creates/migrates application and RAG tables, installs TimescaleDB
and pgvector, converts observations to a hypertable,
and imports daily history. The separate gap job then downloads missing HCDP days. Schema/data/API
work is performed at container startup, not during `docker build`.
A named volume retains the
database across restarts. Data files are mounted read-only and are never included
in the image; `.env` is excluded from the build context.

Inspect initialization and gap-download progress and its exit status:

```powershell
docker compose logs -f ingest gap-fill rag-init
docker compose ps -a
```

Gap-fill logs include timestamped source numbers, station/variable/date, the gap
number within that series, HTTP attempts and retry delays, returned record counts,
completeness, committed inserts, insufficient-data skips, per-source summaries,
and final totals. A request-start line appears before the network call, so a slow
request is visible along with its timeout. Credentials are omitted from logs.

`outputs/ingestion/gap-report.json` is updated atomically before each request and
after each outcome. While active it has `status: running`, `phase`, `current`,
`updated_utc`, elapsed time, and cumulative/per-source counters. `remaining` covers
gaps discovered in sources scanned so far; it does not include unscanned sources.
After completion, the phase becomes `finished`. These snapshots are monitoring
information; restarting still discovers gaps from the committed database values.

The database and pgAdmin stay running after the jobs exit. If HCDP is unavailable
or its token is missing, only `gap-fill` fails; the historical import remains
available. If the historical import fails, gap filling does not start.

For database, historical import and pgAdmin without API downloading:

```powershell
docker compose up -d --build db ingest pgadmin
```

Inspect or stop the service without removing its data:

```powershell
docker compose ps
docker compose down
```

Changing database initialization credentials in `.env` does not change an existing
volume's PostgreSQL credentials. Database images are defined in `compose.yaml`,
not `.env`. The PostgreSQL 17 image is pinned to the exact digest verified during
this deployment, and pgAdmin is pinned to version 9.19.0. Database upgrades are
explicit image changes. The upstream database entrypoint enables TimescaleDB on
a fresh database; the Python schema job also ensures the extension exists and
applies the additive migration on subsequent invocations. To explicitly rerun the jobs:

```powershell
docker compose run --rm ingest
docker compose run --rm --no-deps gap-fill
```

To fill a specific range without reimporting history:

```powershell
docker compose run --rm --no-deps gap-fill python scripts/download_gap_data.py --start 2026-08-01 --end 2026-08-31 --max-requests 100
```

## pgAdmin

Open [pgAdmin](http://localhost:5050), or the port set by `PGADMIN_PORT`. Sign in
with `PGADMIN_DEFAULT_EMAIL` and `PGADMIN_DEFAULT_PASSWORD` from `.env`. These are
the web login credentials, separate from the PostgreSQL credentials.

Expand **Servers → Drought Database** and enter `db_password` when prompted. The
saved connection already uses Compose hostname `db`, port `5432`, and your
configured `db_name` / `db_user`. The small pgAdmin entrypoint generates its server
definition with JSON serialization, including names containing quotes or special
characters; it does not include the database password. pgAdmin imports this
definition when its own configuration database is first created. On an existing
pgAdmin volume, edit the saved server if database names or usernames change.

Both ports bind to loopback on the Docker host. For a DigitalOcean Droplet, use
an SSH tunnel from your computer and open the same local pgAdmin URL:

```sh
ssh -L 5050:127.0.0.1:5050 your-user@your-droplet
```

The existing `postgres_data` volume name and Compose project name are preserved.
`pgadmin_data` stores pgAdmin users and saved connections. `docker compose down`
retains both volumes. Initial pgAdmin credentials initialize its persistent user
account; change an existing account's password in pgAdmin rather than changing
the environment variable alone. Container logs rotate at 10 MB, three files per
service. PostgreSQL and pgAdmin have health checks; successful one-shot jobs show
`Exited (0)` in `docker compose ps -a`.

## Run individual Python scripts

Use the existing project environment (`uv sync --locked`). These examples assume
`uv` and an installed project:

```powershell
uv run python scripts/create_tables.py
uv run python scripts/import_historical.py
uv run python scripts/download_gap_data.py --dry-run --start 2026-08-01 --end 2026-08-31
uv run python scripts/download_gap_data.py --start 2026-08-01 --end 2026-08-31 --max-requests 100
```

Each script supports `--env-file PATH`. Import also supports `--source-dir PATH`
and `--historical PATH`. For a combined host-side setup, use
`uv run python scripts/bootstrap_database.py [--start ... --end ...]`.
Gap downloading is the default; use `--skip-gap-download` for CSV-only setup.

Host scripts prefer a nonempty `DATABASE_URL`; otherwise they construct the
connection from `db_*`. Docker ingestion always connects to the Compose `db`
service using the configured local credentials, regardless of `DATABASE_URL`.
The application and scripts now share the same URL builder and can both use
`db_name`, `db_user`, `db_password`, `db_host`, and `db_port` with `DATABASE_URL`
left blank. Alternatively, an explicit application URL overrides those fields:

```dotenv
DATABASE_URL=postgresql://drought:URL_ENCODED_PASSWORD@localhost:5432/drought
```

Reserved URL characters in the password must be percent encoded in a URL. The
separate `db_password` field takes the literal password. Schema creation requires
permission to create the TimescaleDB extension. Existing database owners should
back up before converting a populated observations table, which can take locks.
The additive migration does not drop existing legacy `api_keys` tables or erase
their data; they are no longer mapped or used by the application.

## Import and gap semantics

- The schema includes the tables defined by the application models (no `ApiKey`). Observations
  also have `completeness_pct` and `ingestion_source` columns. Daily records use
  `interval_seconds=86400`, timezone-aware timestamps, and Samoa local dates.
- New station codes preserve CSV names (for example `Aasu Uh` stays `Aasu Uh`).
  Variable codes retain CSV spellings, including `air_temp`. The CSV's misspelled
  `Elevetaion` header is handled, as is a corrected `Elevation` header. Station
  source networks and variable Mesonet code, category and network are retained.
  Station and variable metadata are upserted. Temperature aliases resolve to
  the historical `air_temp` code.
- The importer streams history in batches inside one transaction. Nonfinite and
  missing readings are retained as NULL with quality `missing`; real zeroes are
  retained. Only variables present in the history headers and matching a station's
  weather/stream category are imported. Existing usable observations are preserved
  on reruns; missing/invalid keys can be repaired. Historical completeness is kept without applying the
  API download threshold retroactively. Counts include conflicting input keys;
  `observations` counts finite inputs, `missing_values` counts NULL inputs.
  All analytical repositories exclude missing, invalid and nonfinite readings
  from availability, latest timestamps and sample/aggregate counts.
- HCDP downloads select active weather stations with usable Mesonet source IDs.
  The supplied CSV maps five active stations. Other sources (Synoptic, WRCC, NOAA)
  and unmapped stations are reported as skipped; this downloader does not fill
  their gaps. Stream data has no mapping and is imported from CSV only.
- Within the requested range, gaps are days without a finite, non-invalid daily
  observation for each mapped station and variable. Default runs update forward;
  an explicit `--start` allows earlier internal holes to be considered.
  Existing valid historical daily values, including low-completeness values,
  are preserved. Explicitly invalid values can be repaired from the API.
- Without `--start`, each station/variable starts on the day after its latest
  usable stored daily value. For example, if rainfall ends on August 8, updates
  start on August 9. Temperature and rainfall use independent watermarks so a
  newer temperature value cannot skip rainfall dates. NULL/invalid/nonfinite
  readings do not advance a watermark. An already-current series makes no API
  requests. Variables without usable daily history (such as soil moisture in the
  supplied wide CSV) need an explicit `--start`. `--end` defaults to yesterday in Samoa.
  Earlier missing days, including empty API responses followed by later usable
  days, require an explicit `--start` to revisit them. Reports label the mode as
  `forward_update` or `backfill` and record each series' latest usable date.
  Future and incomplete current days are rejected. Dates are inclusive UTC-11
  local days; requests use corresponding UTC timestamps and omit `local_tz`.
- Rainfall interval totals are summed in mm. Other variables use arithmetic means
  of valid interval readings, retaining the units declared by `variables.csv`.
  Confirm sensor units and cadence for the requested period before a large run.
  `HCDP_INTERVAL_SECONDS` defaults to 300 and must match the remote series. Use
  `HCDP_INTERVAL_OVERRIDES={"Tair_1_Avg":300}` for per-variable overrides. Split
  runs and update settings if sampling intervals changed over time; old rainfall
  identifiers may also require changing `sources.source_variable_code`.
- Completeness is distinct valid readings divided by expected readings per local
  day. The default minimum is 95%. Empty or insufficient responses remain gaps,
  never zero rainfall. Duplicates are checked, unexpected station/variable IDs
  and off-cadence timestamps fail validation, and responses hitting the 10,000
  record limit are rejected. API retries cover rate limiting and transient errors.
- Each accepted API day commits separately, so interrupted downloads can resume.
  `--stations "Aasu Uh" "Poloa Uh"` and `--variables precipitation air_temp` narrow
  selection. `--max-requests` bounds a run; zero means unlimited. Large historical
  ranges may require many requests, so inspect `--dry-run` first.
- Reports go to `outputs/ingestion/gap-report.json` (override with `--report`).
  Errors produce exit status 1. No-data and bounded runs report `gaps_remaining`
  with exit status 0; inspect `remaining` and `insufficient`. Dry runs require a
  populated database but do not require a token or make network requests.

## Verification

```powershell
uv run pytest tests/test_database_deployment.py tests/test_ingestion.py -q
```

After a live import, check row counts and the hypertable with your SQL client:

```sql
SELECT count(*) FROM stations;
SELECT count(*) FROM variables;
SELECT count(*) FROM observations;
SELECT hypertable_name FROM timescaledb_information.hypertables;
SELECT ingestion_source, count(*) FROM observations GROUP BY ingestion_source;
```

API reference: [HCDP Swagger documentation](https://hcdp.github.io/hcdp_api_docs/).
Container references: [TimescaleDB Docker image](https://github.com/timescale/timescaledb-docker),
[pgAdmin deployment](https://www.pgadmin.org/docs/pgadmin4/latest/container_deployment.html),
and [Compose startup order](https://docs.docker.com/compose/how-tos/startup-order/).
