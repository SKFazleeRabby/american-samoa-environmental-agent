# Analysis eligibility and available-data drought reports

Implemented November 28, 2026. This policy supersedes the earlier dashboard
requirement for complete fixed-network rainfall and 30 complete baseline windows.

## Configurable exclusions

The local `.env` and `.env.example` now contain:

```dotenv
ANALYSIS_EXCLUDED_STATIONS=Gml Smo
```

Use comma-separated canonical station codes, for example
`Gml Smo,Airport5101`. Matching ignores case and surrounding whitespace. A blank
value includes all otherwise eligible stations. After editing, recreate the API
and MCP containers with `docker compose up -d --build` so their settings reload.
Compose preserves a deliberately blank value instead of restoring the default.

Excluded stations retain their database status and source mappings. Ingestion,
Data Explorer discovery, raw records, charts, and exports continue to work. The
dashboard removes them from its analysis network and prevents explicit selection
for analysis. The station catalog exposes `analysis_excluded` so the dashboard can
hide excluded choices without hiding them in Explorer.

AI station discovery, observation repositories, generic aggregates/extrema,
station comparisons, and drought tools enforce the same policy. A direct request
for an excluded station's analysis returns an explanatory error; multi-station
queries omit excluded inputs. Agent instructions prohibit substituting an
external source to analyze an excluded station.

## Available-data methodology

1. Form each local day's equal-weight mean from whichever eligible active
   stations have finite, nonconflicting rainfall readings, including partial
   accumulations. Station membership may vary by day and year.
2. For SPI and historical comparisons, compute the mean of available daily
   rainfall within each matched seasonal window. Compare like statistics—current
   available-day mean against historical available-day means. Using means avoids
   treating the mere absence of some days as zero rainfall. Recorded period sums
   remain separate fields and are never extrapolated to fill missing rainfall.
3. Fit the existing zero-adjusted gamma SPI model to available 1991–2020 samples.
   Two distinct positive reference values are the minimum for a usable fit; 30
   reference years remain recommended. Absent current data, insufficient samples,
   or an unusable gamma fit still produce an explicit unavailable result.
4. Compute empirical historical percentile from available matched-window means,
   including ties. One or more historical means suffice for an empirical rank;
   sample count and coverage must accompany it. Percent-of-normal compares the
   current available-day mean to the mean of historical available-day means.
5. Mark these results **provisional**. They are not standard complete-record SPI
   or official USDM classifications. Missing sensor hours, sparse history,
   seasonal gaps, and changing stations can bias both the index and percentile.

Reports expose current observed/expected days, day coverage, station-day record
coverage, sampling completeness when known, unknown-completeness counts, baseline
sample count, baseline day coverage, and baseline mean station-day coverage.
Unknown percentages remain NULL. Available-data historical charts show mm/day
so their plotted statistic matches the percentile calculation.

Confirmed dry spells continue to use qualifying readings: an under-sampled zero
does not confirm a rain-free day. Missing qualifying days break the confirmed
run. The complete-day projection used by gap planning is unchanged, preserving
partial-data upgrades on later ingestion runs.

## Storage and deployment

`006_available_daily.sql` creates an indexed recorded-daily projection carrying
values, quality flags, and percentages, with an idempotent backfill and live
insert/update/delete/truncate maintenance. It includes partial readings without
altering raw data or the separate complete-day projection. Schema initialization
applies it automatically before ingestion and service startup. A bounded raw
fallback supports installations that have not yet applied the migration.

## Verification record

The backend regression suite passed 138 tests; three real PostgreSQL integration
tests and 25 frontend tests also passed. Tests cover configurable exclusions,
continued GML Explorer access, partial historical windows, reduced calibration
samples, mean-based percentile comparisons, coverage, confirmed dry spells, and
both projections. Docker builds, live migration, API, and UI are verified.

For the live November 18–27, 2026 dashboard, six stations are analysis-eligible.
GML remains active in Explorer. Temperature and RH use 6/6 stations; soil moisture
uses 5/6 because Airport has no verified soil-moisture source.

The latest completed SPI month is October 2026. Available-data area estimates are
SPI-3 −0.7268, SPI-6 0.5839, and SPI-12 0.3180, using 30 historical window means.
The November 18–27 rainfall percentile is 40, with 96.67% current station-day
record coverage and 90.35% sampling completeness. The available rainfall is
68.6396 mm accumulated from daily reporting-station means. These remain
provisional despite having 30 reference samples, because contributor sets and
sensor coverage differ across the record.

The prior NOAA work is included in this change; see
[NOAA date-range downloads and import validation](noaa-weather-downloads.md).
Ignored machine-readable evidence is under `outputs/ingestion/`, including
`available-analysis-final.json` and the final dashboard screenshot.
