# Partial observations and Airport rainfall: implementation record

Implemented and verified on November 28, 2026 (Pacific/Honolulu).

## Acquisition and storage

The bulk gap worker now retains all daily outcomes. HCDP completeness is the
number of valid, distinct interval readings divided by expected readings ×100.
Nonempty results below the configured 95% threshold are stored as `partial` with
their observed accumulation/mean and actual percentage. No-data outcomes are
NULL with 0% completeness and quality `missing`. A recorded zero remains zero.
Partial rainfall is an observed accumulation, not an estimate of full-day rainfall.

Upserts preserve complete existing values, repair missing/invalid observations,
and replace partial values only when coverage improves. Raw staging preserves
native units; conversion happens once when projecting a day into database units.

Explorer displays and exports the percentage and partial status. Strict analytical
queries and the maintained complete daily projection exclude partial values.
Schema initialization applies the idempotent `005_partial_observations.sql`
migration automatically; it does not delete raw readings.

Airport5101 rainfall now uses NOAA AWC station NSTU, following the supplied
`AS_NWS_yesterday_acquisition (1).R` as reference; the R script was not executed.
For each Samoa report date, take the maximum nonmissing `pcp24hr`, convert inches
to mm using ×25.4, and round to two decimals. Do not sum overlapping 24-hour
reports. The script's 0/1 completeness becomes 0/100%. Missing reports remain NULL.
The database date is the Samoa report date, as in the script's output; explicit
pipeline date bounds do not receive an additional helper-function day increment.
This is a reported rolling 24-hour summary, not reconstructed midnight-to-midnight
rainfall. The supplied script defines no Airport temperature or humidity method.

The NOAA client uses a custom User-Agent, bounded windows, request pacing,
transient retries, response validation, and durable raw caching. NOAA documents
a 30-day retention window and response limits in its [API reference](https://aviationweather.gov/data/api/).
Only whole Samoa days inside that window are requested; older ranges are reported
explicitly as unavailable rather than filled with invented readings.

## Live rerun

The deployed Compose gap worker completed in 16.3 seconds with 15 HTTP attempts,
504 completed windows, and zero errors. Existing HCDP staged responses were reused.

| Database outcome | Rows written or upgraded |
| --- | ---: |
| HCDP partial observations with actual percentages | 759 |
| Airport rainfall observations with 100% completeness | 18 |
| Missing outcomes, NULL value and 0% completeness | 4,949 |
| Total | 5,726 |

NOAA staging covers October 30–November 27, 2026; some days lack a precipitation
summary. Requested Airport dates March 9–October 29 are outside current retention
and need an archive source. They were not claimed as recovered.

A full comparison of 9,595 staged daily outcomes against raw database rows found
zero mismatches in values, percentages, or quality flags: 3,887 threshold-qualified,
759 partial, and 4,949 missing outcomes. No partial rows appeared in the complete
daily projection. An immediate repeat took 3.2 seconds, made zero HTTP requests
and zero database writes, and reported 5,708 unchanged outcomes.

Actual API, CSV, and browser checks included:

| Station/date | Rainfall | Completeness |
| --- | ---: | ---: |
| Vaipito Uh, November 17, 2026 | 0.508 mm | 92.70833333333334% |
| Vaipito Uh, November 18, 2026 | 0 mm | 70.13888888888889% |
| Airport5101, November 26, 2026 | 1.78 mm | 100% |
| Airport5101, November 27, 2026 | 23.37 mm | 100% |

Explorer rounds displayed percentages to two decimals; the API and database retain
precision. Local ignored evidence is under `outputs/ingestion/`:
`gap-report-partial-and-noaa.json`, `partial-completeness-audit.json`, and
`vaipito-completeness.jpg`. The current `gap-report.json` contains the warm repeat.

## Validation

- 77 focused ingestion, provider, deployment, dashboard, and Explorer tests passed.
- 85 additional backend regression tests passed across the initial run and the
  focused visualization rerun. Two stale visualization test fixtures were changed
  from `air_temperature` to the registry's existing `air_temp` code.
- 25 frontend tests passed.
- Two real PostgreSQL integration tests passed, including partial upgrades,
  downgrade prevention, NULL/zero distinction, once-only soil moisture conversion,
  rollback, idempotent migration, and Airport registration/acquisition.
- Docker images built successfully; schema migration and deployed API, CSV,
  Explorer, cold ingestion, warm repeat, and full database audit were verified.
