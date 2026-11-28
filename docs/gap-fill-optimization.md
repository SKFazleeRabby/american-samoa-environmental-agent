# Gap-fill optimization record — November 28, 2026

The previous worker fetched one station/variable/day at a time, committed one daily
row per transaction, and slept 0.25 seconds per attempt. Its running report showed
about 5,950 requests, including 2,816 insufficient-data days, while processing
source 16 of 25. It did not persist raw or empty responses for reuse.

The replacement downloads bounded ranges concurrently, atomically stages each
series/day, applies the existing daily aggregation and 95% completeness rules,
and writes chunks through one database connection. A persisted scan floor keeps
earlier pending dates discoverable after out-of-order commits or interruptions.
Newer dates are prioritized, followed by older discovered gaps. Old daily rows
that are already usable remain unchanged. Empty/insufficient data remain missing.

## Before/after measurements

Live API differential: the same 28 days, Poloa `Tair_1_Avg`, November 1–28, 2024.
No production database observations were written by this benchmark.

| Mode | HTTP attempts | Seconds |
| --- | ---: | ---: |
| Daily baseline, including original 0.25-second sleep | 28 | 59.671 |
| Two 14-day requests in parallel, including raw staging | 2 | 0.432 |
| Offline cleanup from staged responses | 0 | 0.066 |

All daily means and completeness percentages matched exactly. SHA-256 of both
daily outputs: `273330896dc4e9c64eda192ed5fb8759b8a779797c781b6c4f6b56c0b67c133a`.
This cohort measured 138.3x faster downloads/staging; it is not a guarantee for
the entire corpus or a controlled estimate across repeated network trials.

Database differential: 500 identical daily values, a disposable TimescaleDB,
current dashboard/Explorer triggers, and equally primed Timescale partitions.

| Mode | Commits | Seconds |
| --- | ---: | ---: |
| Individual transactions | 500 | 1.102 |
| 250-row pipelined chunks | 2 | 0.122 |

Values, dates, quality flags, and completeness matched. This measured 9.0x faster
inserts. The disposable database was removed; production data were untouched.

Detailed machine-readable measurements remain in the ignored local directory
`outputs/ingestion/gap-benchmark-2026-11-28/`.

## Validation and decision

- 42 offline ingestion, range/cache/rollback, unit-conversion, and deployment checks passed.
- Two real PostgreSQL/Timescale checks passed, covering the existing read models and download-only staging,
  network-free insertion, measured zero, missing-row repair, preservation of an
  existing usable value, live read-model maintenance, and atomic batch rollback.
- Tests cover capped-response subdivision, rejection of capped individual days,
  durable split progress, request budgets, expired cache/offline behavior,
  cache refresh, actual API variable-name fields, wrong-source responses,
  bounded initial seeding, and restart discovery of older holes.
- Retain the pipeline: measured throughput improved while tested values and
  quality rules were preserved. Aggregate AI relevance metrics are not used to
  evaluate this ingestion-only change; changing the database during a language
  benchmark would confound that comparison.

## Deployed catch-up and restart verification

The first production catch-up checked 9,326 daily gaps in 701 HTTP attempts,
inserted 3,707 usable observations in 123 transactions, and finished in 794.1
seconds (13.2 minutes) with no errors. Its immediate restart took 2.9 seconds,
made zero HTTP attempts, and inserted zero duplicate rows.

Eight additional mapped series had no usable historical watermark. They received
a bounded initial fetch of the last 30 completed Samoa days: 240 days staged in
24 HTTP attempts, with 162 additional usable values inserted in 5.1 seconds.
Initial seeding is now automatic and configurable; `--start` remains available
for explicit longer backfills.

The upstream variable catalog confirms `SM_1_Avg` is m³/m³, while the application
stores soil moisture in percent. A unit check caught this before committing the
change. The 102 newly seeded soil values were corrected by multiplying by 100,
in one transaction guarded by exact previous value, source, timestamp, quality
flag, and this run's initial-seed provenance. Native raw staging remains unchanged.
Both fresh ingestion and reprocessing now apply the conversion exactly once.

An audit recalculated all 9,566 staged days against the live daily read model:
3,869 usable days matched, 5,697 insufficient days remained absent, and there
were no mismatches or improperly filled missing days. All 25 mapped series then
completed another warm run in 2.9 seconds with zero HTTP attempts and zero inserts.
The final `gaps_remaining` status means the upstream evidence does not meet the
95% completeness rule; the worker has finished successfully rather than hanging.
Stations without an HCDP mapping remain explicitly listed as skipped.

Operational evidence is preserved locally in `outputs/ingestion/`: the legacy
report, first bulk report, initial-seed report, final warm report, live audit, and
soil-unit correction record. [HCDP API reference](https://hcdp.github.io/hcdp_api_docs/).

Operational details and commands: [database ingestion](database-ingestion.md).
