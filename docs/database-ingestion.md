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
```

`db_uuser` is accepted if `db_user` is absent. Keep `.env` private. Quote values
containing dotenv/Compose special characters; single quotes preserve literal `$`.
Docker Compose uses the lowercase `db_*` keys above. Python scripts also accept
uppercase `DB_*` keys, with uppercase taking precedence.

```powershell
docker compose up -d --build
```

The multi-target `docker/Dockerfile` uses the upstream
`timescale/timescaledb:latest-pg17` database image and a separate `python:3.14-slim`
ingestion image. PostgreSQL and TimescaleDB come preinstalled in the database
image; they are not Python dependencies. The worker installs only its three
pinned Python libraries with the upstream uv image, without `requirements.txt`.

At runtime, the database entrypoint creates the database/user from `POSTGRES_*`.
Compose waits for database health, then starts the one-shot ingestion service.
The worker creates/migrates tables, converts observations to a hypertable,
imports daily history, and downloads missing HCDP weather days. Schema/data/API
work is performed at container startup, not during `docker build`.
A named volume retains the
database across restarts. Data files are mounted read-only and are never included
in the image; `.env` is excluded from the build context.

Inspect initialization and gap-download progress and its exit status:

```powershell
docker compose logs -f ingest
docker compose ps -a
```

The database stays running when the worker exits. A missing token or an API
failure fails the worker, while a committed historical import remains available.
The Python convenience runner waits for initialization to finish and returns its
exit code. It also supports a chosen date range or a CSV-only run:

```powershell
python docker/run.py --start 2026-08-01 --end 2026-08-31
python docker/run.py --skip-gap-download
```

Inspect or stop the service without removing its data:

```powershell
docker compose ps
docker compose down
```

Changing database initialization credentials in `.env` does not change an existing
volume's PostgreSQL credentials. The database image is defined in Dockerfile,
not `.env`. For a fixed deployment, pin the `FROM` image to a tested tag/digest.
The extension init SQL runs only on a fresh volume; the Python schema migration
runs whenever the worker is invoked, including on existing volumes. To explicitly
rerun the pipeline after a completed worker:

```powershell
docker compose run --rm ingest
```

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
- Gaps are days without a finite, non-invalid daily observation for each mapped
  station and variable. Both internal holes and trailing days are considered.
  Existing valid historical daily values, including low-completeness values,
  are preserved. Explicitly invalid values can be repaired from the API.
- Without `--start`, each station/variable starts at its earliest stored daily
  date. Variables without daily history (such as soil moisture in the supplied
  wide CSV) need an explicit `--start`. `--end` defaults to yesterday in Samoa.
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
uv run pytest tests/test_ingestion.py -q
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
Container reference: [TimescaleDB Docker image](https://github.com/timescale/timescaledb-docker).
