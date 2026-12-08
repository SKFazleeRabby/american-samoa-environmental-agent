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

### UH Mesonet soil moisture, humidity and solar radiation

The gap worker refreshes sensor mappings at startup for these confirmed stations:
1311 (Poloa Uh), 1312 (Aasu Uh), 1313 (Vaipito Uh), 1316 (Afono Uh), and
1319 (Aunuu Uh). Existing databases receive the mappings without reimporting
historical observations. Dry runs do not modify metadata.

| Database variable | HCDP variable | Daily aggregation | Stored unit |
|---|---|---|---|
| Soil moisture | `SM_1_Avg` | Mean of available five-minute readings | % (native m³/m³ multiplied by 100) |
| Relative humidity | `RH_1_Avg` | Mean of available five-minute readings | % |
| Solar radiation | `SWin_1_Avg` | Mean of available five-minute readings | W/m² |

`SWin_1_Avg` is solar radiation, not relative humidity. It replaces the outdated
`Rin_1_Avg` source mapping. Missing readings remain missing and incomplete daily
means remain labeled partial. Recorded zero is retained. Existing complete
measurements are preserved by the gap-fill upsert.

To backfill these variables over an explicit window:

```powershell
uv run python scripts/download_gap_data.py --start 2026-11-01 --end 2026-11-30 --stations "Poloa Uh" "Aasu Uh" "Vaipito Uh" "Afono Uh" "Aunuu Uh" --variables soil_moisture relative_humidity solar_radiation
```

Omit the date arguments to use each station/variable's independent forward-update
watermark. The default worker includes all registered variables. The resumable
pipeline seeds variables without recorded history using its bounded initial-lookback
setting; use an explicit start date to retrieve older gaps.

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
| `gap-fill` | Download HCDP, GML SMO, and Airport NOAA days, retaining partial readings and completeness | Runs once after a successful import |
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

Gap filling uses bounded multi-day range requests (14 days by default), four
download threads, durable raw-response staging, and a single database writer.
Daily observations are committed in chunks of up to 250 rows, with a two-second
flush check between completed windows. HTTP retries use numeric Retry-After when supplied. Responses
that reach the 10,000-record bound are split; a capped single day is rejected.
Logs show range requests, attempts/timeouts, staging/cache hits, window progress,
batch commits, and final totals. Credentials are omitted from logs.

`outputs/ingestion/gap-report.json` is updated atomically after planning and each
completed window. It includes `requested` (actual HTTP attempts, including retries
and splits), `planned_windows`, `finished_windows`, `downloaded_days`, `cached_days`,
`inserted`, `insufficient`, `commit_batches`, `database_seconds`, and per-source
counters. All sources are planned before downloads start, so `remaining` covers
the complete selected scan. Empty API days are stored as NULL with 0% completeness,
never as zero rain. Partial days retain their observed value and actual percentage.
The final phase is `finished`; `complete_with_missing` means processing finished
but some days have partial or missing observations. Reports include `partial_days`,
`missing_days`, `complete_days`, and provider `unavailable_ranges`.

Raw responses, including empty days, are cached under
`outputs/ingestion/hcdp-cache` for 24 hours by default. They are excluded from Git
and persist through container replacement. `scan-floors.json` preserves the earliest
pending scan per series, so parallel/current-first commits cannot hide earlier
holes after a crash or request limit. The first upgraded run adopts the old gap
report's backlog. Usable dates are checked through the maintained daily projection
when available. Explicit `--start` still supports arbitrary historical backfills.

Tuning variables are `HCDP_WORKERS` (1–8, default 4), `HCDP_WINDOW_DAYS` (1–31,
default 14), `HCDP_INSERT_BATCH_SIZE` (default 250), and
`HCDP_CACHE_TTL_SECONDS` (default 86400). Known sampling cadence further limits
window size below the expected record cap. Series without any usable daily history
receive an initial 30-completed-day fetch, controlled by `HCDP_INITIAL_LOOKBACK_DAYS`
or `--initial-lookback-days` (0 disables initial seeding). This establishes a
checkpoint even when the upstream response is empty; `--start` explicitly selects
longer historical backfills. `--refresh-cache` re-fetches cached days;
`--cached-only` processes staged responses regardless of age without network calls.
Concurrent workers for the same database are rejected with an advisory lock.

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

To fetch the missing data first and then clean/insert it entirely locally, use
the same scope and cache directory in both phases:

```powershell
docker compose run --rm --no-deps gap-fill python scripts/download_gap_data.py --download-only --start 2026-08-01 --end 2026-08-31
docker compose run --rm --no-deps gap-fill python scripts/download_gap_data.py --cached-only --start 2026-08-01 --end 2026-08-31
```

Normal `docker compose up -d --build` performs both stages in a streaming pipeline
automatically, without holding the entire backlog in memory. Network responses
are staged before aggregation; inserts preserve complete existing observations,
repair missing/invalid keys, and upgrade partial observations when coverage improves.
A request-limited run is resumable from staging.
HCDP's `SM_1_Avg` is a volumetric fraction (m³/m³); ingestion converts it to
percent when the database variable unit is `%`. Raw staging retains native units,
so reprocessing cannot double-convert database values. Both API variable-name
fields (`variable` and `var_id`) are checked when supplied.
The prior daily implementation is retained under `--legacy-daily` for differential
benchmarking. See [the measured optimization record](gap-fill-optimization.md).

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
  Airport5101 rainfall additionally uses NOAA AWC station NSTU, following the
  supplied R acquisition script; temperature and derived relative humidity use
  METAR hourly means. Gml Smo uses NOAA's annual hourly files for measured
  temperature at 2 m, relative humidity, and rainfall. Other unmapped sources are skipped. Stream data
  has no API mapping and is imported from CSV only.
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
  supplied wide CSV) receive the configured initial lookback. `--end` defaults to yesterday in Samoa.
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
  day, stored on the 0–100 scale. The default 95% threshold classifies quality;
  it no longer discards lower-coverage observations. Nonempty days below the
  threshold have quality `partial`; empty responses have NULL value and quality
  `missing`, never inferred zero rainfall. Duplicates are checked, unexpected station/variable IDs
  and off-cadence timestamps fail validation, and responses hitting the 10,000
  record limit are rejected. API retries cover rate limiting and transient errors.
- Daily outcomes commit in batches, so interrupted downloads can resume.
  `--stations "Aasu Uh" "Poloa Uh"` and `--variables precipitation air_temp` narrow
  selection. `--max-requests` bounds a run; zero means unlimited. Large historical
  ranges may require many requests, so inspect `--dry-run` first.
- Reports go to `outputs/ingestion/gap-report.json` (override with `--report`).
  Errors produce exit status 1. Finished scans with partial/empty results report
  `complete_with_missing`; bounded runs can report `gaps_remaining`, both with exit
  status 0. Inspect the report counters. Dry runs require a
  populated database but do not require a token or make network requests.

## Verification

Airport rainfall uses the maximum nonmissing `pcp24hr` report per Samoa report
date, converts inches to millimetres with ×25.4, and rounds to two decimals.
Completeness is 100% when a summary exists and 0% otherwise, following the R
script's binary indicator. This is a reported rolling 24-hour rainfall summary;
it is not reconstructed calendar-day rainfall. Only rainfall is defined by that
script. Separate METAR processing supplies temperature and derived RH, with
reporting hours /24 ×100 completeness; no Airport soil moisture is supplied.
The public AWC endpoint retains 30 days; older requested ranges are
reported as unavailable and require an archive source.

For GML SMO historical ranges and yesterday, use the new
[NOAA date-range downloader](noaa-weather-downloads.md). Annual files are fetched
once per UTC year, cleaned using NOAA's sentinels, and aggregated to Samoa days.
The latest annual file may lag the requested date; unpublished days stay missing.

Migration `006_available_daily.sql` adds a separate indexed recorded-daily
projection, including partial observations and their quality/percentages, for
available-data analysis. It leaves the complete-day projection used by gap
planning intact. [Analysis exclusions and provisional history/SPI methods](analysis-policy.md)
are configured independently of ingestion and Explorer access.

Explorer and its CSV export expose `completeness_pct` and partial status.
Migration `005_partial_observations.sql`, applied automatically during schema
setup, keeps partial values out of the complete daily analytical projection
without deleting raw observations. See the [implementation and live rerun record](partial-and-airport-gap-fill.md).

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
